"""Offline, halted advisory recovery diagnostics; no cleanup or launch."""
from .advisory_fixture_transcript import FIXTURE_MODEL_SHA256
from .ollama_armed import inspect_armed_dispatch


def inspect_claimed_recovery(db, store, ticket, *, halted=None):
    """Compare the exact latest ledger attempt and armed receipt twice.

    Intended for the future exclusive runtime owner. A successful result
    is historical evidence only, not a lease, a drain attestation or proof
    of inference. Separate snapshots cannot exclude ABA/rollback or changes
    after the read. Never retry, clear or mutate either database here.
    """
    if halted is not True:
        raise PermissionError('halted advisory recovery inspection required')
    if type(ticket) is not dict:
        raise ValueError('invalid advisory ticket')
    ticket = dict(ticket)
    receipt = inspect_armed_dispatch(db, ticket)
    attempt = store.inspect_recovery_ticket(ticket, halted=halted)
    if (store.inspect_recovery_ticket(ticket, halted=halted) != attempt
            or inspect_armed_dispatch(db, ticket) != receipt):
        raise PermissionError('advisory recovery records changed')
    if attempt['model_sha256'] == FIXTURE_MODEL_SHA256:
        raise ValueError('synthetic fixture is not an Ollama recovery')
    if attempt['state'] == 'REVIEWED' and receipt['state'] != 'CLAIM_RECORDED':
        raise PermissionError('reviewed Ollama attempt lacks dispatch claim')
    return dict(plan_id=attempt['plan_id'], attempt=attempt['attempt'],
                reservation_id=receipt['reservation_id'],
                request_sha256=receipt['request_sha256'],
                claim_state=receipt['state'], body_sha256=receipt['body_sha256'],
                ledger_state=attempt['state'], failure_reason=attempt['reason'],
                requires_reconciliation=True, dispatch_permitted=False,
                worker_drained=False, clear_permitted=False, retry_permitted=False,
                external_authority=False)
