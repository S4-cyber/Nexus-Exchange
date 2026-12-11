"""Offline v2 reservation binding candidate; no dispatch or authority.

Use the same single owner-controlled ledger location, never a parallel budget
or a reset of v1 history. Migration, authenticated task identity, protected key
storage, worker exit evidence and runtime admission are not implemented here.
"""
from hashlib import sha256
import hmac
import os
import re
import uuid

from .sam_registration_budget import (
    RegistrationBudget, MAX_ROWS, WINDOW, COOLDOWN, MAX_REQUESTS,
    _OUTCOMES, _permit, _stamp, _token,
)

_SCHEMA = ('CREATE TABLE reservations (seq INTEGER PRIMARY KEY, token TEXT NOT NULL, '
           'reserved INTEGER NOT NULL, completed INTEGER, outcome TEXT, '
           'task TEXT NOT NULL, binding TEXT NOT NULL, claimed INTEGER)')
_DIGEST = re.compile(r'[0-9a-f]{64}')
CLAIM_WINDOW = 30
MAX_TASK_ATTEMPTS = 3


def request_binding(secret, uei, api_key):
    """HMAC of the exact fixed registration query; never retain input values.

    Secret must be independently random and protected by the trusted caller.
    A binding is not a signature of consent, and must not be publicly logged.
    """
    if (type(secret) is not bytes or len(secret) != 32
            or type(uei) is not str or not re.fullmatch(r'[A-Z0-9]{12}', uei)
            or type(api_key) is not str or not re.fullmatch(r'[A-Za-z0-9_-]{8,256}', api_key)
            or api_key in uei):
        raise ValueError('SAM_BINDING_INVALID')
    query = ('sam-registration-v3\0GET\0api.sam.gov:443\0/entity-information/v3/entities\0'
             'samRegistered=Yes\0includeSections=entityRegistration\0' + uei + '\0' + api_key)
    return hmac.new(secret, query.encode('ascii'), sha256).hexdigest()


def _scope(task, binding):
    if not _token(task) or type(binding) is not str or not _DIGEST.fullmatch(binding):
        raise ValueError('SAM_BINDING_SCOPE_INVALID')


def _check_reservation_history(rows, stamp, task, binding):
    """Shared admission predicate for structurally validated ledger rows."""
    if len(rows) >= MAX_ROWS:
        raise PermissionError('SAM_BUDGET_CAPACITY_EXHAUSTED')
    if rows and (rows[-1][3] is None or stamp - rows[-1][3] < COOLDOWN):
        raise PermissionError('SAM_BUDGET_OPEN_OR_COOLDOWN')
    if sum(stamp - row[2] < WINDOW for row in rows) >= MAX_REQUESTS:
        raise PermissionError('SAM_BUDGET_WINDOW_EXHAUSTED')
    attempts = [row for row in rows if row[5] == task]
    if attempts and (len(attempts) >= MAX_TASK_ATTEMPTS or attempts[-1][4] != 'FAILED'
                     or attempts[-1][6] != binding):
        raise PermissionError('SAM_BINDING_TASK_BLOCKED')


class BoundRegistrationBudget(RegistrationBudget):
    """Single-use claim and three lifetime reservations per immutable task.

    Only FAILED permits a newly approved retry; interruption or evidence ready
    for review terminates that task. An unclaimed reservation still consumes
    capacity. A stale claim cannot release capacity or imply worker termination.
    """
    def initialize(self):
        fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        with self._transaction(initial=True) as db:
            db.execute(_SCHEMA)

    @staticmethod
    def _check_schema(db):
        rows = db.execute('SELECT type,name,tbl_name,sql FROM main.sqlite_master LIMIT 2').fetchall()
        if rows != [('table', 'reservations', 'reservations', _SCHEMA)]:
            raise ValueError('SAM_BINDING_SCHEMA_INVALID')

    @staticmethod
    def _history(db):
        base = RegistrationBudget._history(db)
        extra = db.execute('SELECT task,binding,claimed FROM main.reservations '
                           'ORDER BY seq LIMIT ?', (MAX_ROWS + 1,)).fetchall()
        if len(base) != len(extra):
            raise ValueError('SAM_BINDING_HISTORY_INVALID')
        tasks = {}
        rows = []
        for row, (task, binding, claimed) in zip(base, extra):
            _scope(task, binding)
            _, _, reserved, completed, outcome = row
            count, prior_binding, prior_outcome = tasks.get(task, (0, binding, 'FAILED'))
            if (prior_binding != binding or count >= MAX_TASK_ATTEMPTS or prior_outcome != 'FAILED'
                    or (claimed is not None and (type(claimed) is not int
                        or not reserved <= claimed <= reserved + CLAIM_WINDOW
                        or (completed is not None and claimed > completed)))
                    or (outcome == 'REVIEW_REQUIRED' and claimed is None)):
                raise ValueError('SAM_BINDING_HISTORY_INVALID')
            tasks[task] = count + 1, binding, outcome
            rows.append(row + (task, binding, claimed))
        return rows

    def reserve(self, now, *, task, binding, approved=None, quota_confirmed=None, halt_check=None):
        _permit(approved, quota_confirmed, halt_check)
        _scope(task, binding)
        stamp = _stamp(now)
        with self._transaction() as db:
            rows = self._history(db)
            _check_reservation_history(rows, stamp, task, binding)
            token = uuid.uuid4().hex
            _permit(approved, quota_confirmed, halt_check)
            db.execute('INSERT INTO main.reservations VALUES (?,?,?,NULL,NULL,?,?,NULL)',
                       (len(rows)+1, token, stamp, task, binding))
            self._history(db)
        return token

    @staticmethod
    def _pending(rows, token, task, binding, stamp):
        if not rows:
            raise PermissionError('SAM_BINDING_NOT_MATCHED')
        row = rows[-1]
        if (row[1] != token or row[3] is not None or row[5:7] != (task, binding)
                or stamp < row[2]):
            raise PermissionError('SAM_BINDING_NOT_MATCHED')
        return row

    def claim(self, token, now, *, task, binding, approved=None, quota_confirmed=None, halt_check=None):
        """Durably consume a matching claim once, without making a request."""
        _permit(approved, quota_confirmed, halt_check)
        _scope(task, binding)
        if not _token(token):
            raise ValueError('SAM_BINDING_TOKEN_INVALID')
        stamp = _stamp(now)
        with self._transaction() as db:
            row = self._pending(self._history(db), token, task, binding, stamp)
            if row[7] is not None or stamp - row[2] > CLAIM_WINDOW:
                raise PermissionError('SAM_BINDING_CLAIM_BLOCKED')
            _permit(approved, quota_confirmed, halt_check)
            db.execute('UPDATE main.reservations SET claimed=? WHERE seq=?', (stamp, row[0]))
            self._history(db)

    def finish(self, token, now, outcome, *, task, binding):
        """Account only after trusted coordinator confirms worker has stopped."""
        _scope(task, binding)
        stamp = _stamp(now)
        if not _token(token) or type(outcome) is not str or outcome not in _OUTCOMES:
            raise ValueError('SAM_BINDING_COMPLETION_INVALID')
        with self._transaction() as db:
            row = self._pending(self._history(db), token, task, binding, stamp)
            if ((row[7] is not None and stamp < row[7])
                    or (outcome == 'REVIEW_REQUIRED' and row[7] is None)):
                raise PermissionError('SAM_BINDING_COMPLETION_BLOCKED')
            db.execute('UPDATE main.reservations SET completed=?,outcome=? WHERE seq=?',
                       (stamp, outcome, row[0]))
            self._history(db)
