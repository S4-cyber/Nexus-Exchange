"""Conservative offline scope check for authenticated registration history.

Only the sealed ledger may supply validated history. A matching result is
not quota, consent, permission or a reservation. Never log the scope.
"""
from hashlib import sha256
import hmac
import json

from .sam_registration_scope import canonical_registration_scope
from .sam_registration_binding import MAX_TASK_ATTEMPTS, _DIGEST, _check_reservation_history
from .sam_registration_budget import _stamp


def check_scope_history(secret, uei, api_key, rows):
    """Accept empty or entirely matching history; never reconcile by guessing.

    A legacy opaque task cannot be attributed to an entity from its HMAC
    alone. Until reviewed lineage is available, a different task or binding
    anywhere in history blocks the preview, including another valid entity.
    Rows must already have passed the sealed ledger's structural and MAC
    checks in the same transaction. No time or provider quota check here.
    """
    scope = canonical_registration_scope(secret, uei, api_key)
    expected = (scope['task'], scope['binding'])
    if any(row[5:7] != expected for row in rows):
        raise PermissionError('SAM_SCOPE_HISTORY_REVIEW_REQUIRED')
    if (len(rows) >= MAX_TASK_ATTEMPTS
            or any(row[3] is None or row[4] != 'FAILED' for row in rows)):
        raise PermissionError('SAM_SCOPE_TASK_BLOCKED')
    return scope


def check_consent_scope_history(secret, uei, api_key, rows):
    """Bind an offline preview to exact authenticated history, not just the query.

    Only the sealed ledger supplies validated ordered rows. This domain is
    deliberately distinct from the request binding used by reservations.
    It is not a durable approval or a dispatch permit. Never log the result.
    """
    scope = check_scope_history(secret, uei, api_key, rows)
    payload = json.dumps([scope['task'], scope['binding'], rows],
                         ensure_ascii=True, separators=(',', ':'), allow_nan=False).encode('ascii')
    binding = hmac.new(secret, b'nexus.sam-registration-consent.v1\0' + payload, sha256).hexdigest()
    return {'task': scope['task'], 'binding': binding}


def check_consent_reservation_readiness(secret, uei, api_key, rows, *, expected_binding, now):
    """Check a trusted preview against exact history and local pacing only.

    The caller must hold the authenticated ledger transaction. A matching pin
    is not evidence of human consent. This observation allocates nothing and
    must never be cached as permission for a later reservation.
    """
    stamp = _stamp(now)
    if type(expected_binding) is not str or not _DIGEST.fullmatch(expected_binding):
        raise PermissionError('SAM_CONSENT_NOT_MATCHED')
    current = check_consent_scope_history(secret, uei, api_key, rows)
    if not hmac.compare_digest(expected_binding, current['binding']):
        raise PermissionError('SAM_CONSENT_NOT_MATCHED')
    scope = canonical_registration_scope(secret, uei, api_key)
    _check_reservation_history(rows, stamp, scope['task'], scope['binding'])
    return {'local_readiness': True, 'external_authority': False, 'dispatch_enabled': False}
