"""Read-only worker admission recovery evidence; never launch or clear."""
from . import advisory_launch_marker as marker
from .ollama_armed import _require_claim_schema, _read_dispatch_claim
from .ollama_worker_admission import _require_schema


def _read_binding(db, token):
    rows = db.execute("""SELECT
        CASE WHEN typeof(reservation_id)='text' AND length(CAST(reservation_id AS BLOB))=64
             THEN CAST(reservation_id AS BLOB) END,
        CASE WHEN typeof(request_sha256)='text' AND length(CAST(request_sha256 AS BLOB))=64
             THEN CAST(request_sha256 AS BLOB) END,
        CASE WHEN typeof(body_sha256)='text' AND length(CAST(body_sha256 AS BLOB))=64
             THEN CAST(body_sha256 AS BLOB) END
        FROM main.advisory_worker_binding_v1
        WHERE reservation_id=? OR reservation_id=? LIMIT 2""", (token, token.encode('ascii'))).fetchall()
    if not rows:
        return None
    if len(rows) != 1 or type(rows[0]) is not tuple or len(rows[0]) != 3:
        raise PermissionError('ambiguous worker binding; reconcile without replay')
    try:
        if any(type(value) is not bytes for value in rows[0]):
            raise ValueError('invalid binding field')
        receipt = tuple(marker._validate(value.decode('ascii')) for value in rows[0])
        if receipt[0] != token:
            raise ValueError('reservation mismatch')
    except ValueError:
        raise PermissionError('invalid worker binding; reconcile without replay') from None
    return receipt


def inspect_worker_binding(db, ticket, *, halted=None):
    """Inspect three durable records in one read snapshot on an intact DB.

    Missing evidence never permits replay. The separate ledger, halt freshness,
    OS identity, database rollback and worker/server drain are not attested.
    """
    if halted is not True:
        raise PermissionError('halted worker recovery inspection required')
    return _inspect_worker_binding(db, ticket)


def require_active_worker_binding(db, ticket, expected_body_sha256):
    """Require a recorded exact binding; this is not a running-state attestation.

    No authority, drain, or proof that a native worker exists. The owner must
    independently revalidate halt state and hold exclusive runtime ownership.
    """
    pin = marker._validate(expected_body_sha256)
    receipt = _inspect_worker_binding(db, ticket)
    if receipt['state'] != 'BINDING_RECORDED' or receipt['body_sha256'] != pin:
        raise PermissionError('exact consumed worker binding required')


def _inspect_worker_binding(db, ticket):
    if (type(ticket) is not dict or set(ticket) != {'reservation_id', 'request_sha256', 'plan_id', 'attempt'}
            or type(ticket['attempt']) is not int or not 1 <= ticket['attempt'] <= 3):
        raise ValueError('invalid advisory ticket')
    token = marker._validate(ticket['reservation_id'])
    request = marker._validate(ticket['request_sha256'])
    marker._validate(ticket['plan_id'])
    marker._autocommit(db)
    db.execute('BEGIN')
    try:
        marker._require_durability(db)
        marker._require_mutable_schema(db)
        _require_claim_schema(db)
        _require_schema(db)
        if marker._read(db) != token:
            raise PermissionError('exact advisory launch reservation required')
        dispatch = _read_dispatch_claim(db, token)
        binding = _read_binding(db, token)
        if dispatch is not None and dispatch[1] != request:
            raise PermissionError('dispatch request mismatch; reconcile without replay')
        if binding is not None and binding != dispatch:
            raise PermissionError('worker binding mismatch; reconcile without replay')
        state = ('BINDING_RECORDED' if binding is not None else
                 'DISPATCH_ONLY' if dispatch is not None else 'NO_DISPATCH')
        result = dict(state=state, reservation_id=token, request_sha256=request,
                      body_sha256=dispatch[2] if dispatch is not None else None,
                      requires_reconciliation=True, dispatch_permitted=False,
                      worker_drained=False, clear_permitted=False, retry_permitted=False,
                      external_authority=False)
        db.execute('COMMIT')
        return result
    except BaseException:
        if db.in_transaction:
            db.execute('ROLLBACK')
        raise
