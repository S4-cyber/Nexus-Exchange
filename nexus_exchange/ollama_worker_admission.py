"""Review-only durable consumption of one previously recorded dispatch claim.

The future exclusive coordinator must consume this slot before creating a
worker, then retain original handles and the armed marker through cleanup.
No worker launch, runtime wiring, recovery clearance or execution authority.
A committed slot is never retried, even if no worker was created.
"""
import sqlite3

from . import advisory_launch_marker as marker
from .ollama_armed import _disk_required, _require_claim_schema, _read_dispatch_claim

_SCHEMA = ('CREATE TABLE advisory_worker_binding_v1 (reservation_id TEXT PRIMARY KEY NOT NULL, '
           'request_sha256 TEXT NOT NULL, body_sha256 TEXT NOT NULL) WITHOUT ROWID')
_MAX_BINDINGS = 10000


def _require_schema(db):
    if db.execute("SELECT type='table' AND sql=? FROM main.sqlite_master "
                  "WHERE name='advisory_worker_binding_v1' COLLATE NOCASE", (_SCHEMA,)).fetchone() != (1,):
        raise PermissionError('missing or unexpected worker binding schema')
    for catalog in ('main.sqlite_master', 'temp.sqlite_master'):
        if db.execute(f"SELECT 1 FROM {catalog} WHERE type='trigger' "
                      "AND tbl_name='advisory_worker_binding_v1' COLLATE NOCASE LIMIT 1").fetchone():
            raise PermissionError('unexpected worker binding trigger')
    if db.execute("""SELECT 1 FROM main.sqlite_master AS m
        JOIN pragma_foreign_key_list(m.name, 'main') AS fk
        WHERE m.type='table' AND (
            m.name='advisory_worker_binding_v1' COLLATE NOCASE OR
            fk."table"='advisory_worker_binding_v1' COLLATE NOCASE) LIMIT 1""").fetchone():
        raise PermissionError('unexpected worker binding foreign key')


def initialize_worker_bindings(db):
    """Explicit idle first provisioning only, not a runtime repair/migration.

    The original trusted database must be independently established. Existing
    historical dispatch receipts require a separately reviewed migration.
    """
    with marker._mutation(db):
        _disk_required(db)
        _require_claim_schema(db)
        if (marker.pending(db) or db.execute('SELECT 1 FROM main.advisory_dispatch_v1 LIMIT 1').fetchone()
                or db.execute("SELECT 1 FROM main.sqlite_master WHERE "
                              "name='advisory_worker_binding_v1' COLLATE NOCASE").fetchone()):
            raise PermissionError('worker bindings require idle first provisioning')
        db.execute(_SCHEMA.replace('CREATE TABLE ', 'CREATE TABLE main.', 1))
        _require_schema(db)


def claim_worker_binding(db, ticket, expected_body_sha256, *, approved=None, halted=None):
    """Consume a single binding slot in the same transaction as receipt checks.

    Returns None only after commit; competing callers on the same intact DB
    cannot both succeed. No lease, process identity, ledger validation, fresh
    halt attestation, server drain or grant. The caller must check those
    independently; deletion/rollback or bypass of this helper defeats it.
    """
    if approved is not True or halted is not False:
        raise PermissionError('explicit local consent and running state required')
    if (type(ticket) is not dict or set(ticket) != {'reservation_id', 'request_sha256', 'plan_id', 'attempt'}
            or type(ticket['attempt']) is not int or not 1 <= ticket['attempt'] <= 3):
        raise ValueError('invalid advisory ticket')
    ticket = dict(ticket)
    token = marker._validate(ticket['reservation_id'])
    request = marker._validate(ticket['request_sha256'])
    marker._validate(ticket['plan_id'])
    body = marker._validate(expected_body_sha256)
    receipt = (token, request, body)
    try:
        with marker._mutation(db):
            _require_claim_schema(db)
            _require_schema(db)
            if marker._read(db) != token or _read_dispatch_claim(db, token) != receipt:
                raise PermissionError('exact armed dispatch receipt required')
            if db.execute('SELECT 1 FROM main.advisory_worker_binding_v1 '
                          'WHERE reservation_id=? OR reservation_id=? LIMIT 1',
                          (token, token.encode('ascii'))).fetchone():
                raise PermissionError('worker binding consumed; reconcile without replay')
            count = db.execute('SELECT count(*) FROM (SELECT 1 FROM main.advisory_worker_binding_v1 LIMIT ?)',
                               (_MAX_BINDINGS,)).fetchone()
            if type(count) is not tuple or len(count) != 1 or type(count[0]) is not int or count[0] >= _MAX_BINDINGS:
                raise PermissionError('worker binding capacity requires owner review')
            changed = db.execute('INSERT INTO main.advisory_worker_binding_v1 VALUES (?,?,?)', receipt)
            if changed.rowcount != 1 or db.execute('SELECT reservation_id,request_sha256,body_sha256 '
                    'FROM main.advisory_worker_binding_v1 WHERE reservation_id=?', (token,)).fetchone() != receipt:
                raise PermissionError('worker binding not persisted')
    except sqlite3.Error:
        raise PermissionError('worker binding unconfirmed; reconcile without replay') from None
