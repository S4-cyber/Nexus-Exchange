"""Unwired atomic SAM accounting admission, not an execution permit.

Trusted owner coordinator only. Pins are private, not human authentication or
consent. A committed claim consumes capacity even if no worker ever starts.
Never log pins, scope, tokens or credentials; no network or worker calls here.
"""
import hmac
from hashlib import sha256
from uuid import uuid4

from .sam_registration_binding import _DIGEST
from .sam_registration_budget import COOLDOWN, MAX_REQUESTS, MAX_ROWS, WINDOW, _permit, _stamp
from .sam_registration_key import _exists
from .sam_registration_preflight import check_scope_history
from .sam_registration_seal import SealedRegistrationBudget, _seal

_DOMAIN = b'nexus.sam-registration-admission.v1\0'


def _check_storage(budget):
    if type(budget) is not SealedRegistrationBudget:
        raise ValueError('SAM_ADMISSION_STORAGE_INVALID')
    if any(_exists(budget.path.with_name(budget.path.name + suffix))
           for suffix in ('-journal', '-wal', '-shm')):
        raise PermissionError('SAM_SCOPE_HISTORY_REVIEW_REQUIRED')


def _candidate(secret, uei, api_key, rows, stamp):
    scope = check_scope_history(secret, uei, api_key, rows)
    if len(rows) >= MAX_ROWS:
        raise PermissionError('SAM_BUDGET_CAPACITY_EXHAUSTED')
    if rows and stamp - rows[-1][3] < COOLDOWN:
        raise PermissionError('SAM_BUDGET_OPEN_OR_COOLDOWN')
    if sum(stamp - row[2] < WINDOW for row in rows) >= MAX_REQUESTS:
        raise PermissionError('SAM_BUDGET_WINDOW_EXHAUSTED')
    payload = (scope['task'] + scope['binding'] + _seal(secret, rows)).encode('ascii')
    return scope, hmac.new(secret, _DOMAIN + payload, sha256).hexdigest()


def preview_admission(budget, uei, api_key, now):
    """Return a private pin for exact request and authenticated history only."""
    _check_storage(budget)
    stamp = _stamp(now)
    with budget._authenticated_transaction() as (db, secret):
        _, pin = _candidate(secret, uei, api_key, budget._history(db), stamp)
        return pin


def reserve_and_claim(budget, uei, api_key, now, *, pin, approved=None,
                      quota_confirmed=None, halt_check=None):
    """Recheck scope and pin, insert claimed row and reseal in one transaction.

    Caller must independently enforce fresh one-use owner consent, verified
    provider quota and a trusted non-reentrant halt check. No runtime wiring
    yet; a valid accounting receipt is explicitly not permission to dispatch.
    No auto-recovery, retry, refund, key provisioning or external authority.
    """
    _permit(approved, quota_confirmed, halt_check)
    _check_storage(budget)
    if type(pin) is not str or not _DIGEST.fullmatch(pin):
        raise PermissionError('SAM_ADMISSION_PIN_NOT_MATCHED')
    stamp = _stamp(now)
    with budget._authenticated_transaction() as (db, secret):
        rows = budget._history(db)
        scope, expected = _candidate(secret, uei, api_key, rows, stamp)
        if not hmac.compare_digest(pin, expected):
            raise PermissionError('SAM_ADMISSION_PIN_NOT_MATCHED')
        token = uuid4().hex
        _permit(approved, quota_confirmed, halt_check)
        db.execute('INSERT INTO main.reservations VALUES (?,?,?,NULL,NULL,?,?,?)',
                   (len(rows) + 1, token, stamp, scope['task'], scope['binding'], stamp))
        budget._history(db)
        _permit(approved, quota_confirmed, halt_check)
    return dict(scope, token=token, external_authority=False, dispatch_enabled=False)
