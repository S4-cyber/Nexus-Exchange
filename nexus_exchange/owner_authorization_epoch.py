"""Durable local owner-role generation; not authentication or an action permit.

Trusted coordinator and private local directory required. Provision explicitly
once, initially disabled. Never initialize as recovery from a missing store.
A snapshot is not authority; serialize actual admission with revocation.
No protection against a privileged writer replacing or rolling back the file.
"""
from contextlib import contextmanager
from pathlib import Path
import os
import re
import sqlite3

_MAX = 1_000_000_000
_DENIED = 'OWNER_AUTHORIZATION_STATE_UNAVAILABLE'
_SCHEMA = ('CREATE TABLE owner_epoch (slot INTEGER PRIMARY KEY CHECK(slot=1), '
           'subject TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision BETWEEN 1 AND 1000000000), '
           'enabled INTEGER NOT NULL CHECK(enabled IN (0,1)))')


def _subject(value):
    if type(value) is not str or re.fullmatch('[0-9a-f]{32}', value) is None:
        raise PermissionError(_DENIED)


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
            if self._path.is_symlink() or not self._path.is_file():
                raise PermissionError(_DENIED)
            db = sqlite3.connect(self._path.as_uri() + '?mode=rw', uri=True,
                                 timeout=2, isolation_level=None)
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('PRAGMA synchronous=FULL')
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            if db.execute('PRAGMA journal_mode').fetchone()[0] not in ('delete', 'truncate', 'persist', 'wal'):
                raise PermissionError(_DENIED)
            yield db
            db.commit()
        except (OSError, sqlite3.Error, ValueError):
            raise PermissionError(_DENIED) from None
        finally:
            if db is not None:
                db.close()

    def initialize(self, subject):
        """Explicit first provisioning, never overwrites existing state."""
        _subject(subject)
        try:
            # Exclusive creation; failed provisioning leaves a denied store.
            os.close(os.open(self._path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            with self._transaction(write=True) as db:
                db.execute(_SCHEMA)
                db.execute('INSERT INTO main.owner_epoch VALUES (1, ?, 1, 0)', (subject,))
                if self._read(db, subject) != (1, False):
                    raise PermissionError(_DENIED)
            return 1
        except OSError:
            raise PermissionError(_DENIED) from None

    @staticmethod
    def _read(db, subject):
        schema = db.execute('SELECT type, name, sql FROM main.sqlite_master LIMIT 2').fetchall()
        if schema != [('table', 'owner_epoch', _SCHEMA)]:
            raise PermissionError(_DENIED)
        rows = db.execute('SELECT slot, subject, revision, enabled FROM main.owner_epoch LIMIT 2').fetchall()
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
            result = db.execute('UPDATE main.owner_epoch SET revision=?, enabled=? WHERE slot=1 AND revision=?',
                                (revision + 1, int(enabled), revision))
            if result.rowcount != 1 or self._read(db, subject) != (revision + 1, enabled):
                raise PermissionError(_DENIED)
            return revision + 1
