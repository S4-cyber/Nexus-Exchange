"""Existing-archive-only local receipt deletion primitives; no source access."""
from contextlib import contextmanager
from pathlib import Path
import re
import sqlite3


@contextmanager
def open_existing_archive(path):
    """Open a trusted local archive without creating or migrating its schema."""
    path = Path(path)
    if not path.is_absolute() or path.is_symlink() or not path.is_file():
        raise ValueError('COMPILED_ARCHIVE_UNAVAILABLE')
    db = sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, timeout=5, isolation_level=None)
    try:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA synchronous=FULL')
        rows = db.execute("SELECT type FROM main.sqlite_master WHERE name COLLATE BINARY='observations_v1'").fetchall()
        if rows != [('table',)]:
            raise ValueError('COMPILED_ARCHIVE_UNAVAILABLE')
        yield db
    finally:
        db.close()


def revoke_exact(db, key, manifest, *, check_active):
    """Own one transaction, delete only the exact main-table receipt, verify before commit."""
    for digest in (key, manifest):
        if type(digest) is not str or not re.fullmatch('[0-9a-f]{64}', digest):
            raise ValueError('INVALID_ORGANIZATION_DIGEST')
    check_active()
    if db.in_transaction:
        # Preserve the public SQLite transaction-conflict contract.
        raise sqlite3.OperationalError('ORGANIZATION_WRITE_REQUIRES_OWN_TRANSACTION')
    db.execute('BEGIN IMMEDIATE')
    try:
        rows = db.execute("SELECT type FROM main.sqlite_master WHERE name COLLATE NOCASE='organization_claims_v1'").fetchall()
        if rows and rows != [('table',)]:
            raise ValueError('INVALID_ORGANIZATION_MEMORY_SCHEMA')
        deleted = 0
        if rows:
            for schema in ('main', 'temp'):
                if db.execute(f"SELECT 1 FROM {schema}.sqlite_master WHERE type='trigger' AND tbl_name COLLATE NOCASE='organization_claims_v1' LIMIT 1").fetchone():
                    raise ValueError('ORGANIZATION_MEMORY_TRIGGER_REJECTED')
            scope = ' WHERE opportunity_key COLLATE BINARY=? AND manifest_sha256 COLLATE BINARY=?'
            table = 'main.organization_claims_v1'
            count = db.execute('SELECT count(*) FROM (SELECT 1 FROM ' + table + scope + ' LIMIT 2)', (key, manifest)).fetchone()[0]
            if count not in (0, 1):
                raise ValueError('INVALID_ORGANIZATION_REVOCATION_SCOPE')
            check_active()
            changes = db.total_changes
            deleted = db.execute('DELETE FROM ' + table + scope, (key, manifest)).rowcount
            if (deleted != count or db.total_changes - changes != count
                    or db.execute('SELECT 1 FROM ' + table + scope + ' LIMIT 1', (key, manifest)).fetchone()):
                raise ValueError('ORGANIZATION_REVOCATION_VERIFICATION_FAILED')
        check_active()
        db.execute('COMMIT')
        return deleted
    except BaseException:
        if db.in_transaction:
            db.execute('ROLLBACK')
        raise
