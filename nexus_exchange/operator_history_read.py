"""Read-only connection boundary for retained Operator local history.

This prevents main-database writes through these connections, not arbitrary
filesystem access or writes through other connections. It never creates or
repairs an archive, and does not authenticate the records it reads.
"""
from pathlib import Path
import re
import sqlite3
import stat

_TABLES = {
    'operator_drafts_v1': ('operator_drafts_v1',),
    'operator_recipients_v1': ('operator_recipients_v1',),
    'operator_threads_v1': ('operator_threads_v1',),
    'sim_invoices_v1': ('sim_invoices_v1', 'sim_receipts_v1'),
    'csv_obligations_v1': ('csv_obligations_v1', 'csv_obligation_notes_v1'),
}


def _history_identity(path):
    """Check the final path entry without following a symlink or reparse point."""
    try:
        info = path.lstat()
    except OSError:
        raise ValueError('existing Operator history database required') from None
    if (not stat.S_ISREG(info.st_mode) or
            getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError('existing Operator history database required')
    return info.st_dev, info.st_ino


def _check_history_identity(path, resolved, expected):
    # This compares path entries, not SQLite's underlying open file handle.
    # A filesystem without file IDs cannot establish replacement detection.
    if _history_identity(path) != expected or _history_identity(resolved) != expected:
        raise ValueError('Operator history database changed')


def _ordinary_table(rows):
    # sqlite_master.type also reports virtual tables as 'table'. Inspect the
    # stored CREATE statement without querying the target or invoking a module.
    return (len(rows) == 1 and rows[0][0] == 'table' and
            isinstance(rows[0][1], str) and
            re.match(r'^CREATE\s+TABLE\b', rows[0][1], re.IGNORECASE) is not None)


def open_history(path, *, table):
    """Open one existing local history with SQLite read-only enforcement."""
    if type(table) is not str or table not in _TABLES:
        raise ValueError('unsupported Operator history table')
    path = Path(path)
    identity = _history_identity(path)
    resolved = path.resolve(strict=True)
    _check_history_identity(path, resolved, identity)
    db = sqlite3.connect(resolved.as_uri() + '?mode=ro', uri=True,
                         timeout=5, isolation_level=None)
    try:
        _check_history_identity(path, resolved, identity)
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA query_only=ON')
        if (db.execute('PRAGMA query_only').fetchone() != (1,)
                or db.execute('PRAGMA trusted_schema').fetchone() != (0,)):
            raise ValueError('read-only history protection unavailable')
        for name in _TABLES[table]:
            rows = db.execute('SELECT type, sql FROM main.sqlite_master WHERE name=? LIMIT 2',
                              (name,)).fetchall()
            if not _ordinary_table(rows):
                raise ValueError('existing Operator history schema missing or ambiguous')
        _check_history_identity(path, resolved, identity)
        return db
    except BaseException:
        db.close()
        raise


def guard_obligation_write(db):
    """Reject unexpected schema objects inside an obligation write transaction."""
    if not db.in_transaction:
        raise ValueError('obligation write transaction required')
    for name in _TABLES['csv_obligations_v1']:
        rows = db.execute('SELECT type, sql FROM main.sqlite_master WHERE name=? COLLATE NOCASE',
                          (name,)).fetchall()
        if not _ordinary_table(rows):
            raise ValueError('obligation table missing or ambiguous')
        if db.execute('SELECT 1 FROM sqlite_temp_master WHERE name=? COLLATE NOCASE '
                      "AND type IN ('table','view') LIMIT 1", (name,)).fetchone() is not None:
            raise ValueError('unexpected obligation table shadow')
        for catalog in ('main.sqlite_master', 'sqlite_temp_master'):
            if db.execute('SELECT 1 FROM ' + catalog + " WHERE type='trigger' "
                          'AND tbl_name=? COLLATE NOCASE LIMIT 1', (name,)).fetchone() is not None:
                raise ValueError('unexpected obligation trigger')


def unique_history_row(cursor):
    """Return zero or one selected row; never silently choose an ambiguous identity."""
    rows = cursor.fetchmany(2)
    if len(rows) > 1:
        raise ValueError('ambiguous Operator history identity')
    return rows[0] if rows else None
