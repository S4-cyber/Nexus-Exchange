"""Unwired local SAM read pacing ledger; no network or authority.

One explicitly provisioned database per owner-controlled runtime, shared by
cooperating callers. Never recreate it to recover missing or damaged history.
The caller owns the directory, clock, consent and worker lifetime. This is not
provider quota verification, tamper/rollback defense or cross-host coordination.
"""
from collections import deque
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import sqlite3
import stat
import uuid

MAX_ROWS = 4096
MAX_BYTES = 1024 * 1024
WINDOW = 86400
COOLDOWN = 60
MAX_REQUESTS = 3
_OUTCOMES = ('FAILED', 'INTERRUPTED', 'REVIEW_REQUIRED')
_TOKEN = re.compile(r'[0-9a-f]{32}')
_SCHEMA = ('CREATE TABLE reservations (seq INTEGER PRIMARY KEY, token TEXT NOT NULL, '
           'reserved INTEGER NOT NULL, completed INTEGER, outcome TEXT)')
_MAX_TIME = 253402300799


def _stamp(now):
    if type(now) is not datetime or now.tzinfo is not timezone.utc:
        raise ValueError('SAM_BUDGET_CLOCK_INVALID')
    stamp = int(now.timestamp())
    if not 0 <= stamp <= _MAX_TIME or now.year < 1970:
        raise ValueError('SAM_BUDGET_CLOCK_INVALID')
    return stamp


def _token(value):
    return type(value) is str and _TOKEN.fullmatch(value) is not None


def _permit(approved, quota_confirmed, halt_check):
    try:
        allowed = (approved is True and quota_confirmed is True and halt_check() is False)
    except Exception:
        allowed = False
    if not allowed:
        raise PermissionError('SAM_BUDGET_NOT_ADMITTED')


class RegistrationBudget:
    """Three attempts per rolling 24 hours, one open attempt, 60-second pacing.

    All reservations consume capacity before any future network call, including
    failures and interruptions. Times are UTC whole seconds. Never auto-expire
    an open attempt. Only a trusted owner coordinator may finish it, after any
    worker has actually stopped. A token is accounting identity, not a permit.
    """
    def __init__(self, path):
        self.path = Path(path)

    def _check_file(self):
        info = self.path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or not 0 <= info.st_size <= MAX_BYTES):
            raise ValueError('SAM_BUDGET_FILE_INVALID')

    def initialize(self):
        """Explicit first-use provisioning only; refuse all existing files."""
        fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        with self._transaction(initial=True) as db:
            db.execute(_SCHEMA)

    @contextmanager
    def _transaction(self, *, initial=False):
        self._check_file()
        try:
            with closing(sqlite3.connect(self.path.resolve().as_uri() + '?mode=rw',
                                         uri=True, timeout=5, isolation_level=None)) as db:
                db.execute('PRAGMA trusted_schema=OFF')
                db.execute('PRAGMA synchronous=FULL')
                if db.execute('PRAGMA journal_mode').fetchone() != ('delete',):
                    raise ValueError('SAM_BUDGET_JOURNAL_INVALID')
                if db.execute('PRAGMA synchronous').fetchone() != (2,):
                    raise ValueError('SAM_BUDGET_DURABILITY_INVALID')
                db.execute('BEGIN IMMEDIATE')
                try:
                    if not initial:
                        self._check_schema(db)
                    yield db
                    self._check_schema(db)
                    db.execute('COMMIT')
                except BaseException:
                    if db.in_transaction:
                        db.execute('ROLLBACK')
                    raise
        except sqlite3.Error:
            raise ValueError('SAM_BUDGET_STORAGE_UNAVAILABLE') from None

    @staticmethod
    def _check_schema(db):
        rows = db.execute('SELECT type,name,tbl_name,sql FROM main.sqlite_master LIMIT 2').fetchall()
        if rows != [('table', 'reservations', 'reservations', _SCHEMA)]:
            raise ValueError('SAM_BUDGET_SCHEMA_INVALID')

    @staticmethod
    def _history(db):
        rows = db.execute('SELECT seq,token,reserved,completed,outcome FROM main.reservations '
                          'ORDER BY seq LIMIT ?', (MAX_ROWS + 1,)).fetchall()
        if len(rows) > MAX_ROWS:
            raise ValueError('SAM_BUDGET_HISTORY_LIMIT')
        recent = deque()
        seen = set()
        last = None
        for index, (seq, token, reserved, completed, outcome) in enumerate(rows, 1):
            if (seq != index or not _token(token) or token in seen
                    or type(reserved) is not int or not 0 <= reserved <= _MAX_TIME
                    or (last is not None and reserved - last < COOLDOWN)):
                raise ValueError('SAM_BUDGET_HISTORY_INVALID')
            seen.add(token)
            while recent and reserved - recent[0] >= WINDOW:
                recent.popleft()
            if len(recent) >= MAX_REQUESTS:
                raise ValueError('SAM_BUDGET_HISTORY_INVALID')
            recent.append(reserved)
            if completed is None:
                if outcome is not None or index != len(rows):
                    raise ValueError('SAM_BUDGET_HISTORY_INVALID')
            elif (type(completed) is not int or not reserved <= completed <= _MAX_TIME
                  or outcome not in _OUTCOMES):
                raise ValueError('SAM_BUDGET_HISTORY_INVALID')
            last = completed
        return rows

    def reserve(self, now, *, approved=None, quota_confirmed=None, halt_check=None):
        _permit(approved, quota_confirmed, halt_check)
        stamp = _stamp(now)
        with self._transaction() as db:
            rows = self._history(db)
            if len(rows) >= MAX_ROWS:
                raise PermissionError('SAM_BUDGET_CAPACITY_EXHAUSTED')
            if rows:
                completed = rows[-1][3]
                if completed is None or stamp - completed < COOLDOWN:
                    raise PermissionError('SAM_BUDGET_OPEN_OR_COOLDOWN')
            if sum(stamp - row[2] < WINDOW for row in rows) >= MAX_REQUESTS:
                raise PermissionError('SAM_BUDGET_WINDOW_EXHAUSTED')
            token = uuid.uuid4().hex
            _permit(approved, quota_confirmed, halt_check)
            db.execute('INSERT INTO main.reservations VALUES (?,?,?,NULL,NULL)',
                       (len(rows)+1, token, stamp))
            self._history(db)
        return token

    def finish(self, token, now, outcome):
        """Account for an ended attempt even during halt; never refund it."""
        stamp = _stamp(now)
        if not _token(token) or type(outcome) is not str or outcome not in _OUTCOMES:
            raise ValueError('SAM_BUDGET_COMPLETION_INVALID')
        with self._transaction() as db:
            rows = self._history(db)
            if (not rows or rows[-1][1] != token or rows[-1][3] is not None
                    or stamp < rows[-1][2]):
                raise PermissionError('SAM_BUDGET_COMPLETION_NOT_MATCHED')
            db.execute('UPDATE main.reservations SET completed=?,outcome=? WHERE seq=?',
                       (stamp, outcome, rows[-1][0]))
            self._history(db)
