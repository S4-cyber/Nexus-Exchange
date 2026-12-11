"""Halted cross-ledger diagnostics for the binding-aware worker protocol."""
from .advisory_fixture_transcript import FIXTURE_MODEL_SHA256
from .ollama_binding_recovery import inspect_worker_binding


def inspect_bound_reconciliation(db, store, ticket, *, halted=None):
    """Compare repeated snapshots without granting launch, cleanup or retry.

    The trusted exclusive owner must establish database identity, halt state
    and worker/server drain independently. Separate SQLite snapshots cannot
    detect ABA, rollback, or changes after the final read. Legacy reviewed
    attempts without binding records require separate owner reconciliation.
    """
    if halted is not True:
        raise PermissionError('halted worker reconciliation required')
    if type(ticket) is not dict:
        raise ValueError('invalid advisory ticket')
    ticket = dict(ticket)
    receipt = inspect_worker_binding(db, ticket, halted=halted)
    attempt = store.inspect_recovery_ticket(ticket, halted=halted)
    if (store.inspect_recovery_ticket(ticket, halted=halted) != attempt
            or inspect_worker_binding(db, ticket, halted=halted) != receipt):
        raise PermissionError('worker reconciliation records changed')
    if (any(type(attempt[k]) is not type(ticket[k]) or attempt[k] != ticket[k]
            for k in ('plan_id', 'attempt', 'reservation_id', 'request_sha256'))
            or any(receipt[k] != ticket[k] for k in ('reservation_id', 'request_sha256'))):
        raise PermissionError('worker reconciliation identity mismatch')
    if attempt['model_sha256'] == FIXTURE_MODEL_SHA256:
        raise ValueError('synthetic fixture is not an Ollama recovery')
    if attempt['state'] == 'REVIEWED' and receipt['state'] != 'BINDING_RECORDED':
        raise PermissionError('reviewed attempt lacks worker binding; reconcile without replay')
    return dict(plan_id=attempt['plan_id'], attempt=attempt['attempt'],
                reservation_id=receipt['reservation_id'], request_sha256=receipt['request_sha256'],
                binding_state=receipt['state'], body_sha256=receipt['body_sha256'],
                ledger_state=attempt['state'], failure_reason=attempt['reason'],
                requires_reconciliation=True, dispatch_permitted=False,
                worker_drained=False, clear_permitted=False, retry_permitted=False,
                external_authority=False)
