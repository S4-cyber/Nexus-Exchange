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
    if db.execute('SELECT 1 FROM main.advisory_dispatch_v1 WHERE reservation_id=?', (token,)).fetchone():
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
