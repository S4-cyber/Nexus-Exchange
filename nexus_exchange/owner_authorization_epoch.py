"""Durable local owner-role generation; not authentication or an action permit.

Trusted coordinator and private local directory required. Provision explicitly
once, initially disabled. Never initialize as recovery from a missing store.
A snapshot is not authority; serialize actual admission with revocation.
No protection against a privileged writer replacing or rolling back the file.
"""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import os
import re
import sqlite3
import stat

_MAX = 1_000_000_000
_MAX_LOGIN_CLAIMS = 1024
_DENIED = 'OWNER_AUTHORIZATION_STATE_UNAVAILABLE'
_SCHEMA = ('CREATE TABLE owner_epoch (slot INTEGER PRIMARY KEY CHECK(slot=1), '
           'subject TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision BETWEEN 1 AND 1000000000), '
           'enabled INTEGER NOT NULL CHECK(enabled IN (0,1)))')
_LOGIN_SCHEMA = 'CREATE TABLE owner_login_claim (digest TEXT PRIMARY KEY NOT NULL) WITHOUT ROWID'


def _subject(value):
    if type(value) is not str or re.fullmatch('[0-9a-f]{32}', value) is None:
        raise PermissionError(_DENIED)



def _login_digest(subject, expected, login):
    _subject(subject)
    _subject(login)
    if type(expected) is not int or not 1 <= expected <= _MAX:
        raise PermissionError(_DENIED)
    return sha256(f'exchange-owner-login-v1:{subject}:{expected}:{login}'.encode('ascii')).hexdigest()


def _check_windows_storage_name(path):
    """Require ordinary drive-letter paths; lexical only, not a volume/ACL check."""
    if re.fullmatch(r'[A-Za-z]:\\', path.anchor) is None:
        raise PermissionError(_DENIED)
    for part in path.parts[1:]:
        stem = part.partition('.')[0].rstrip(' ').upper()
        if (part.startswith(' ') or part.endswith(('.', ' '))
                or any(ord(c) < 32 or c in '<>:"|?*' for c in part)
                or stem in ('CON', 'PRN', 'AUX', 'NUL', 'CONIN$', 'CONOUT$')
                or re.fullmatch(r'(COM|LPT)[1-9\u00b9\u00b2\u00b3]', stem)):
            raise PermissionError(_DENIED)


def _check_windows_fixed_storage(path):
    _check_windows_storage_name(path)
    from .account_vault import _require_windows_fixed_drive

    _require_windows_fixed_drive(path.anchor)


def _check_epoch_path(path, *, creating):
    """Preflight only; private OS-protected storage remains required."""
    if os.name == 'nt':
        _check_windows_fixed_storage(path)
    if '..' in path.parts:
        raise PermissionError(_DENIED)
    for component in reversed(path.parents):
        info = component.lstat()
        if (not stat.S_ISDIR(info.st_mode)
                or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise PermissionError(_DENIED)
    for suffix in ('', '-journal', '-wal', '-shm'):
        candidate = path.with_name(path.name + suffix)
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            if not creating and not suffix:
                raise PermissionError(_DENIED) from None
            continue
        if (creating or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise PermissionError(_DENIED)


def _observe_owner_store(path, check_path):
    """Recheck path shape and identity, including parent and sidecar preflight.

    Observations are not SQLite handle identities or effective ACL proof.
    Sidecars may legitimately appear or disappear during a transaction.
    """
    from .account_vault import _storage_descriptor_path_snapshot

    check_path(path, creating=False)
    return _storage_descriptor_path_snapshot(str(path))


def _bounded_owner_schema(db, *, limit):
    """Project only bounded metadata; unexpected schema must still deny."""
    return db.execute("""SELECT
        CASE WHEN typeof(type)='text' AND length(CAST(type AS BLOB))<=32 THEN type END,
        CASE WHEN typeof(name)='text' AND length(CAST(name AS BLOB))<=128 THEN name END,
        CASE WHEN typeof(sql)='text' AND length(CAST(sql AS BLOB))<=1024 THEN sql END
        FROM main.sqlite_master ORDER BY name LIMIT ?""", (limit,)).fetchall()


def _configure_owner_connection(db, *, write, denied):
    """Verify required SQLite connection settings before any transaction."""
    if type(write) is not bool:
        raise PermissionError(denied)
    db.execute('PRAGMA trusted_schema=OFF')
    if db.execute('PRAGMA trusted_schema').fetchone() != (0,):
        raise PermissionError(denied)
    for pragma in ('ignore_check_constraints', 'writable_schema', 'read_uncommitted'):
        db.execute(f'PRAGMA {pragma}=OFF')
        if db.execute(f'PRAGMA {pragma}').fetchone() != (0,):
            raise PermissionError(denied)
    db.execute('PRAGMA synchronous=FULL')
    if db.execute('PRAGMA synchronous').fetchone() != (2,):
        raise PermissionError(denied)
    if not write:
        db.execute('PRAGMA query_only=ON')
    if db.execute('PRAGMA query_only').fetchone() != (int(not write),):
        raise PermissionError(denied)


class OwnerAuthorizationEpoch:
    """Single pinned opaque subject; CAS changes are durable and default deny.

    Only trusted provisioning/admin code may call initialize or change. Enabling
    requires independent fresh owner authentication outside this module. Never
    expose these methods to agents. No credentials, tokens or network access.
    """
    def __init__(self, path):
        self._path = Path(path).absolute()

    @contextmanager
    def _transaction(self, *, write):
        db = None
        try:
            observed = _observe_owner_store(self._path, _check_epoch_path)
            mode = 'rw' if write else 'ro'
            db = sqlite3.connect(self._path.as_uri() + '?mode=' + mode, uri=True,
                                 timeout=2, isolation_level=None)
            _configure_owner_connection(db, write=write, denied=_DENIED)
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            if db.execute('PRAGMA journal_mode').fetchone()[0] not in ('delete', 'truncate', 'persist', 'wal'):
                raise PermissionError(_DENIED)
            if _observe_owner_store(self._path, _check_epoch_path) != observed:
                raise PermissionError(_DENIED)
            yield db
            if _observe_owner_store(self._path, _check_epoch_path) != observed:
                raise PermissionError(_DENIED)
            db.commit()
            # Close before the last observation: a replacement during commit
            # or connection teardown must not return a successful result.
            # A denied write may already have committed; never auto-retry.
            db.close()
            db = None
            if _observe_owner_store(self._path, _check_epoch_path) != observed:
                raise PermissionError(_DENIED)
        except (OSError, sqlite3.Error, ValueError, MemoryError):
            raise PermissionError(_DENIED) from None
        finally:
            if db is not None:
                db.close()

    def initialize(self, subject):
        """Explicit first provisioning, never overwrites existing state."""
        _subject(subject)
        try:
            _check_epoch_path(self._path, creating=True)
            # Exclusive creation; failed provisioning leaves a denied store.
            os.close(os.open(self._path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            with self._transaction(write=True) as db:
                db.execute(_SCHEMA)
                db.execute(_LOGIN_SCHEMA)
                db.execute('INSERT INTO main.owner_epoch VALUES (1, ?, 1, 0)', (subject,))
                if self._read(db, subject) != (1, False):
                    raise PermissionError(_DENIED)
            return 1
        except OSError:
            raise PermissionError(_DENIED) from None

    @staticmethod
    def _schema_version(db):
        schema = _bounded_owner_schema(db, limit=3)
        legacy = [('table', 'owner_epoch', _SCHEMA)]
        if schema == legacy:
            return 1
        if schema == legacy + [('table', 'owner_login_claim', _LOGIN_SCHEMA)]:
            return 2
        raise PermissionError(_DENIED)

    @staticmethod
    def _read(db, subject):
        OwnerAuthorizationEpoch._schema_version(db)
        rows = db.execute("""SELECT
            CASE WHEN typeof(slot)='integer' THEN slot END,
            CASE WHEN typeof(subject)='text' AND length(CAST(subject AS BLOB))<=64 THEN subject END,
            CASE WHEN typeof(revision)='integer' THEN revision END,
            CASE WHEN typeof(enabled)='integer' THEN enabled END
            FROM main.owner_epoch LIMIT 2""").fetchall()
        if len(rows) != 1:
            raise PermissionError(_DENIED)
        slot, actual, revision, enabled = rows[0]
        if (type(slot) is not int or slot != 1 or type(actual) is not str or actual != subject
                or type(revision) is not int or not 1 <= revision <= _MAX
                or type(enabled) is not int or enabled not in (0, 1)
                or (revision == _MAX and enabled != 0)):
            raise PermissionError(_DENIED)
        return revision, bool(enabled)

    def current(self, subject):
        """Read fresh generation and role state; missing/corrupt state denies."""
        _subject(subject)
        with self._transaction(write=False) as db:
            return self._read(db, subject)

    def change(self, subject, *, expected, enabled):
        """Exact generation CAS; transitions only, no wrap or silent reissue."""
        _subject(subject)
        if type(expected) is not int or not 1 <= expected < _MAX or type(enabled) is not bool:
            raise PermissionError(_DENIED)
        if enabled and expected == _MAX - 1:
            raise PermissionError(_DENIED)
        with self._transaction(write=True) as db:
            revision, previous = self._read(db, subject)
            if revision != expected or previous is enabled:
                raise PermissionError(_DENIED)
            version = self._schema_version(db)
            # Old stores may be revoked, but cannot be enabled until explicitly upgraded.
            if enabled and version != 2:
                raise PermissionError(_DENIED)
            result = db.execute('UPDATE main.owner_epoch SET revision=?, enabled=? WHERE slot=1 AND revision=?',
                                (revision + 1, int(enabled), revision))
            if result.rowcount != 1 or self._read(db, subject) != (revision + 1, enabled):
                raise PermissionError(_DENIED)
            if version == 2:
                # Old generations are permanently stale; release only their claim digests.
                db.execute('DELETE FROM main.owner_login_claim')
                if db.execute('SELECT 1 FROM main.owner_login_claim LIMIT 1').fetchone() is not None:
                    raise PermissionError(_DENIED)
            return revision + 1

    def upgrade_login_claims(self, subject, *, expected):
        """Explicit, disabled-only migration of the exact legacy schema."""
        _subject(subject)
        if type(expected) is not int or not 1 <= expected <= _MAX:
            raise PermissionError(_DENIED)
        with self._transaction(write=True) as db:
            if self._schema_version(db) != 1 or self._read(db, subject) != (expected, False):
                raise PermissionError(_DENIED)
            db.execute(_LOGIN_SCHEMA)
            if self._schema_version(db) != 2 or self._read(db, subject) != (expected, False):
                raise PermissionError(_DENIED)

    @staticmethod
    def _claim_count(db):
        # SQLite TEXT affinity does not prohibit BLOB values. Validate bounded
        # history in the same transaction as admission, without exporting digests.
        rows = db.execute(
            "SELECT CASE WHEN typeof(digest)='text' AND length(digest)=64 "
            "AND instr(digest, char(0))=0 AND digest NOT GLOB '*[^0-9a-f]*' "
            "THEN 1 ELSE 0 END FROM main.owner_login_claim LIMIT ?",
            (_MAX_LOGIN_CLAIMS + 1,)).fetchall()
        if len(rows) > _MAX_LOGIN_CLAIMS or any(row != (1,) for row in rows):
            raise PermissionError(_DENIED)
        return len(rows)

    def claim_login(self, subject, *, expected, login):
        """Consume one trusted login once per generation, durably; no permit."""
        digest = _login_digest(subject, expected, login)
        with self._transaction(write=True) as db:
            if self._schema_version(db) != 2 or self._read(db, subject) != (expected, True):
                raise PermissionError(_DENIED)
            count = self._claim_count(db)
            if count >= _MAX_LOGIN_CLAIMS:
                raise PermissionError(_DENIED)
            result = db.execute('INSERT INTO main.owner_login_claim VALUES (?)', (digest,))
            if result.rowcount != 1 or db.execute('SELECT digest FROM main.owner_login_claim WHERE digest=?',
                                                   (digest,)).fetchone() != (digest,):
                raise PermissionError(_DENIED)

    def login_is_claimed(self, subject, *, expected, login):
        """Check exact current generation and claim together; not action admission."""
        digest = _login_digest(subject, expected, login)
        with self._transaction(write=False) as db:
            if self._schema_version(db) != 2 or self._read(db, subject) != (expected, True):
                raise PermissionError(_DENIED)
            self._claim_count(db)
            return db.execute('SELECT digest FROM main.owner_login_claim WHERE digest=?',
                              (digest,)).fetchone() == (digest,)
