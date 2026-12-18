"""Review-only terminal recovery of authenticated SAM accounting.

A trusted owner coordinator must hold an exclusive runtime halt and independently
establish durable worker containment before using this candidate. The callbacks
are assertions from that coordinator, not evidence of OS containment or human
identity. No worker, runtime, UI, provider, key provisioning or network access.
Never log private preview pins. Valid snapshot rollback remains undetectable.
"""
from hashlib import sha256
import hmac

from .sam_registration_binding import _DIGEST
from .sam_registration_budget import _stamp, _token
from .sam_registration_key import _exists
from .sam_registration_seal import SealedRegistrationBudget, _seal

_DOMAIN = b'nexus.sam-registration-interruption.v1\0'
_PREVIEW_SECONDS = 30
_FIELDS = frozenset(('pin', 'as_of_utc_seconds', 'open_state', 'external_authority', 'dispatch_enabled'))


class RecoveryDenied(PermissionError):
    """Fixed reason code; no key, ledger contents or filesystem details."""


def _gate(halted_check, containment_check=None):
    if halted_check() is not True:
        raise RecoveryDenied('SAM_RECOVERY_HALT_REQUIRED')
    if containment_check is not None and containment_check() is not True:
        raise RecoveryDenied('SAM_RECOVERY_CONTAINMENT_REQUIRED')


def _storage(budget):
    if type(budget) is not SealedRegistrationBudget:
        raise RecoveryDenied('SAM_RECOVERY_STORAGE_INVALID')
    if any(_exists(budget.path.with_name(budget.path.name + suffix))
           for suffix in ('-journal', '-wal', '-shm')):
        raise RecoveryDenied('SAM_RECOVERY_STORAGE_REVIEW_REQUIRED')


def _open(rows, stamp):
    if not rows or rows[-1][3] is not None:
        raise RecoveryDenied('SAM_RECOVERY_NO_OPEN_ATTEMPT')
    row = rows[-1]
    if stamp < max(row[2], row[7] if row[7] is not None else row[2]):
        raise RecoveryDenied('SAM_RECOVERY_CLOCK_INVALID')
    return row, 'RESERVED' if row[7] is None else 'CLAIMED'


def _claim_identity(attempt):
    if attempt is None:
        return None
    if (type(attempt) is not tuple or len(attempt) != 3
            or not _token(attempt[0]) or not _token(attempt[1])
            or type(attempt[2]) is not str or not _DIGEST.fullmatch(attempt[2])):
        raise RecoveryDenied('SAM_RECOVERY_CLAIM_INVALID')
    return attempt


def _match_claim(row, attempt):
    if attempt is not None and (row[7] is None or not all(
            hmac.compare_digest(actual, expected)
            for actual, expected in zip((row[1], row[5], row[6]), attempt))):
        raise RecoveryDenied('SAM_RECOVERY_CLAIM_NOT_MATCHED')


def _pin(secret, rows, stamp, attempt=None):
    payload = (_seal(secret, rows) + ':' + str(stamp)).encode('ascii')
    domain = _DOMAIN if attempt is None else _DOMAIN + b'claimed\0'
    return hmac.new(secret, domain + payload, sha256).hexdigest()


def preview_interruption(budget, now, *, halted_check=None, claimed_attempt=None):
    """Inspect authenticated history; optionally require the exact claimed receipt.

    The private tuple (token, task, binding) comes from trusted accounting, not
    a UI or agent. Claim-bound pins cannot be used in unbound recovery mode.
    No containment claim, authority or identity values are returned.
    """
    try:
        attempt = _claim_identity(claimed_attempt)
        _gate(halted_check)
        _storage(budget)
        stamp = _stamp(now)
        with budget._authenticated_transaction() as (db, secret):
            rows = budget._history(db)
            row, state = _open(rows, stamp)
            _match_claim(row, attempt)
            pin = _pin(secret, rows, stamp, attempt)
            _gate(halted_check)
        return dict(pin=pin, as_of_utc_seconds=stamp, open_state=state,
                    external_authority=False, dispatch_enabled=False)
    except RecoveryDenied:
        raise
    except Exception:
        raise RecoveryDenied('SAM_RECOVERY_UNAVAILABLE') from None


def recover_interruption(budget, preview, now, *, approved=None,
                         halted_check=None, containment_check=None, claimed_attempt=None):
    """Close exactly the previewed attempt as INTERRUPTED, never refund or retry.

    The coordinator must enforce exclusive halt and stable process-tree closure
    throughout the transaction. Both callbacks must be trusted, bounded and
    non-reentrant. A 30-second UTC age check assumes a trusted clock; the
    coordinator must additionally enforce monotonic owner consent. Recheck
    containment cooperatively before and after the write, not atomically with
    OS state or the final database commit. A denial does not change history.
    For a known worker, the coordinator must supply the exact claimed receipt
    and bind its containment callback to that receipt; unbound mode is retained
    only for the earlier review-only recovery candidate.
    """
    try:
        attempt = _claim_identity(claimed_attempt)
        if approved is not True or not callable(containment_check):
            raise RecoveryDenied('SAM_RECOVERY_APPROVAL_REQUIRED')
        _gate(halted_check, containment_check)
        _storage(budget)
        stamp = _stamp(now)
        if type(preview) is not dict or set(preview) != _FIELDS:
            raise RecoveryDenied('SAM_RECOVERY_PREVIEW_INVALID')
        # Snapshot plain input before calling any further trusted callbacks.
        created, state, pin = (preview['as_of_utc_seconds'], preview['open_state'], preview['pin'])
        if (type(created) is not int or not 0 <= stamp - created < _PREVIEW_SECONDS
                or type(state) is not str or state not in ('RESERVED', 'CLAIMED')
                or type(pin) is not str or not _DIGEST.fullmatch(pin)
                or preview['external_authority'] is not False
                or preview['dispatch_enabled'] is not False):
            raise RecoveryDenied('SAM_RECOVERY_PREVIEW_INVALID')
        with budget._authenticated_transaction() as (db, secret):
            rows = budget._history(db)
            row, current = _open(rows, created)
            _match_claim(row, attempt)
            if current != state or not hmac.compare_digest(pin, _pin(secret, rows, created, attempt)):
                raise RecoveryDenied('SAM_RECOVERY_PREVIEW_CHANGED')
            _gate(halted_check, containment_check)
            expected = rows[:-1] + [row[:3] + (stamp, 'INTERRUPTED') + row[5:]]
            changed = db.execute('UPDATE main.reservations SET completed=?,outcome=? WHERE seq=?',
                                 (stamp, 'INTERRUPTED', row[0]))
            # Validate the exact terminal transition before resealing or
            # reporting success; structural history validation alone cannot
            # establish that the intended write occurred without collateral changes.
            if changed.rowcount != 1 or budget._history(db) != expected:
                raise RecoveryDenied('SAM_RECOVERY_WRITE_MISMATCH')
            _gate(halted_check, containment_check)
        return dict(outcome='INTERRUPTED', external_authority=False, dispatch_enabled=False,
                    containment_independently_verified=False)
    except RecoveryDenied:
        raise
    except Exception:
        raise RecoveryDenied('SAM_RECOVERY_UNAVAILABLE') from None
