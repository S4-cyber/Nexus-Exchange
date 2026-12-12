"""Offline owner-side preflight for a previously armed advisory reservation.

The marker and ledger live in separate databases. These checks are not an
atomic cross-database lease, replay prevention, or proof of worker drain.
The runtime owner must serialize reservation, halt, dispatch and cleanup.
"""
from . import advisory_launch_marker as marker
from .ollama_reserved import prepare_reserved_generate


def prepare_armed_generate(db, store, ticket, original, current, model, model_sha256, *,
                           now, approved=None, halted=None, history_pin=None,
                           current_history_pin=None):
    """Prepare bytes only while the exact reservation is durably armed.

    Never arm or clear a marker, consume an attempt, dispatch, or release a
    reservation on error. Both checks are read-only snapshots; the owner must
    maintain exclusive runtime ownership and recheck halt before dispatch.
    """
    if approved is not True or halted is not False:
        raise PermissionError('explicit local advisory consent and running state required')
    if type(ticket) is not dict:
        raise ValueError('invalid advisory ticket')
    ticket = dict(ticket)
    token = ticket.get('reservation_id')
    marker.require_armed(db, token)
    result = prepare_reserved_generate(store, ticket, original, current, model, model_sha256,
                                       now=now, approved=approved, halted=halted,
                                       history_pin=history_pin, current_history_pin=current_history_pin)
    marker.require_armed(db, token)
    return result


# The receipt contains identifiers/digests only, not prompts, response text,
# credentials, or a grant. It is never automatically deleted or recreated.
_CLAIM_SCHEMA = ('CREATE TABLE advisory_dispatch_v1 (reservation_id TEXT PRIMARY KEY NOT NULL, '
                 'request_sha256 TEXT NOT NULL, body_sha256 TEXT NOT NULL) WITHOUT ROWID')
_MAX_CLAIMS = 10000


def _disk_required(db):
    if db.execute("SELECT file<>'' FROM pragma_database_list WHERE seq=0 AND name='main'").fetchone() != (1,):
        raise PermissionError('durable dispatch claims require a disk database')


def _require_claim_schema(db):
    _disk_required(db)
    if db.execute("SELECT type='table' AND sql=? FROM main.sqlite_master "
                  "WHERE name='advisory_dispatch_v1' COLLATE NOCASE", (_CLAIM_SCHEMA,)).fetchone() != (1,):
        raise PermissionError('missing or unexpected dispatch claim schema')
    for catalog in ('main.sqlite_master', 'temp.sqlite_master'):
        if db.execute(f"SELECT 1 FROM {catalog} WHERE type='trigger' "
                      "AND tbl_name='advisory_dispatch_v1' COLLATE NOCASE LIMIT 1").fetchone():
            raise PermissionError('unexpected dispatch claim trigger')
    if db.execute("""SELECT 1 FROM main.sqlite_master AS m
        JOIN pragma_foreign_key_list(m.name, 'main') AS fk
        WHERE m.type='table' AND (
            m.name='advisory_dispatch_v1' COLLATE NOCASE OR
            fk."table"='advisory_dispatch_v1' COLLATE NOCASE) LIMIT 1""").fetchone():
        raise PermissionError('unexpected dispatch claim foreign key')


def initialize_dispatch_claims(db):
    """Explicit one-time offline provisioning; never call on missing-schema recovery.

    The owner must establish this is the original trusted database. Missing or
    restored historical data cannot be distinguished from a fresh database by
    this helper. No runtime migration or automatic repair is provided.
    """
    with marker._mutation(db):
        _disk_required(db)
        if marker.pending(db) or db.execute("SELECT 1 FROM main.sqlite_master "
                "WHERE name='advisory_dispatch_v1' COLLATE NOCASE").fetchone():
            raise PermissionError('dispatch claims require explicit idle first provisioning')
        db.execute(_CLAIM_SCHEMA.replace('CREATE TABLE ', 'CREATE TABLE main.', 1))
        _require_claim_schema(db)


def _require_available_claim(db, token):
    _require_claim_schema(db)
    if marker._read(db) != token:
        raise PermissionError('exact advisory launch reservation required')
    if _read_dispatch_claim(db, token) is not None:
        raise PermissionError('advisory dispatch already claimed; reconcile without replay')
    count = db.execute('SELECT count(*) FROM (SELECT 1 FROM main.advisory_dispatch_v1 LIMIT ?)',
                       (_MAX_CLAIMS,)).fetchone()
    if type(count) is not tuple or len(count) != 1 or type(count[0]) is not int or count[0] >= _MAX_CLAIMS:
        raise PermissionError('dispatch claim capacity requires owner review')


def claim_armed_generate(db, store, ticket, original, current, model, model_sha256, *,
                         now, approved=None, halted=None, history_pin=None,
                         current_history_pin=None):
    """Return prepared bytes only after a durable, single-use receipt commits.

    Two competing callers using the same intact database cannot both acquire
    the same reservation. A crash after commit consumes the claim even if no
    bytes were sent. Never replay or clear receipts automatically. The owner
    must still serialize the separate ledger and recheck consent, halt and
    worker drain. This helper neither dispatches nor guarantees exactly-once
    external execution, and cannot defend against database deletion/rollback.
    """
    from hashlib import sha256

    if approved is not True or halted is not False:
        raise PermissionError('explicit local advisory consent and running state required')
    if type(ticket) is not dict:
        raise ValueError('invalid advisory ticket')
    ticket = dict(ticket)
    token = marker._validate(ticket.get('reservation_id'))
    request_pin = marker._validate(ticket.get('request_sha256'))
    with marker._mutation(db):
        _require_available_claim(db, token)
    request, raw = prepare_armed_generate(db, store, ticket, original, current, model, model_sha256,
                                         now=now, approved=approved, halted=halted,
                                         history_pin=history_pin, current_history_pin=current_history_pin)
    if (type(request) is not dict or request.get('request_sha256') != request_pin
            or type(raw) is not bytes or not 1 <= len(raw) <= 98304):
        raise ValueError('invalid prepared dispatch request')
    with marker._mutation(db):
        _require_available_claim(db, token)
        digest = sha256(raw).hexdigest()
        receipt = (token, request_pin, digest)
        changed = db.execute('INSERT INTO main.advisory_dispatch_v1 VALUES (?,?,?)', receipt)
        if changed.rowcount != 1 or db.execute('SELECT reservation_id,request_sha256,body_sha256 '
                'FROM main.advisory_dispatch_v1 WHERE reservation_id=?', (token,)).fetchone() != receipt:
            raise PermissionError('dispatch claim not persisted')
    return request, raw



def _read_dispatch_claim(db, token):
    # A corrupt BLOB primary key can compare unequal to the same TEXT token.
    # Search both representations and bound every field before decoding.
    rows = db.execute("""SELECT
        CASE WHEN typeof(reservation_id)='text' AND length(CAST(reservation_id AS BLOB))=64
             THEN CAST(reservation_id AS BLOB) END,
        CASE WHEN typeof(request_sha256)='text' AND length(CAST(request_sha256 AS BLOB))=64
             THEN CAST(request_sha256 AS BLOB) END,
        CASE WHEN typeof(body_sha256)='text' AND length(CAST(body_sha256 AS BLOB))=64
             THEN CAST(body_sha256 AS BLOB) END
        FROM main.advisory_dispatch_v1
        WHERE reservation_id=? OR reservation_id=? LIMIT 2""", (token, token.encode('ascii'))).fetchall()
    if not rows:
        return None
    if len(rows) != 1 or type(rows[0]) is not tuple or len(rows[0]) != 3:
        raise PermissionError('ambiguous dispatch claim; reconcile without replay')
    try:
        if any(type(value) is not bytes for value in rows[0]):
            raise ValueError('invalid claim field')
        receipt = tuple(marker._validate(value.decode('ascii')) for value in rows[0])
        if receipt[0] != token:
            raise ValueError('reservation mismatch')
    except ValueError:
        raise PermissionError('invalid dispatch claim; reconcile without replay') from None
    return receipt


def inspect_armed_dispatch(db, ticket):
    """Inspect one armed receipt in a consistent read-only snapshot.

    Neither presence nor absence proves that a request was transmitted, that
    a process has drained, or that the separately stored ledger is current.
    Never repair, clear, dispatch or retry from this result. Requires a trusted
    original database; deletion or rollback cannot be detected here.
    """
    fields = {'reservation_id', 'plan_id', 'request_sha256', 'attempt'}
    if (type(ticket) is not dict or set(ticket) != fields
            or type(ticket['attempt']) is not int or not 1 <= ticket['attempt'] <= 3):
        raise ValueError('invalid advisory ticket')
    token = marker._validate(ticket['reservation_id'])
    request_pin = marker._validate(ticket['request_sha256'])
    marker._validate(ticket['plan_id'])
    marker._autocommit(db)
    db.execute('BEGIN')
    try:
        marker._require_durability(db)
        marker._require_mutable_schema(db)
        _require_claim_schema(db)
        if marker._read(db) != token:
            raise PermissionError('exact advisory launch reservation required')
        receipt = _read_dispatch_claim(db, token)
        if receipt is not None and receipt[1] != request_pin:
            raise PermissionError('dispatch request mismatch; reconcile without replay')
        result = dict(state='CLAIM_RECORDED' if receipt is not None else 'NO_CLAIM_RECORDED',
                      reservation_id=token, request_sha256=request_pin,
                      body_sha256=receipt[2] if receipt is not None else None,
                      requires_reconciliation=True, dispatch_permitted=False,
                      worker_drained=False, external_authority=False)
        db.execute('COMMIT')
        return result
    except BaseException:
        if db.in_transaction:
            db.execute('ROLLBACK')
        raise
