"""Review-only precreation admission for the staged advisory protocol."""
from .ollama_staging import open_staged_generate, _require_running
from .ollama_worker_admission import claim_worker_binding
from .ollama_binding_recovery import require_active_worker_binding


def consume_staged_worker_admission(db, store, ticket, frame, expected_body_sha256, *,
                                    approved=None, halt_check=None):
    """Consume one durable slot before any native creation by the trusted owner.

    Failures after consumption require reconciliation, never automatic replay.
    No process creation, authorization token, or execution authority is returned.
    The caller must hold exclusive runtime ownership and revalidate the binding,
    ledger and halt state during creation, activation and transmission. Separate
    SQLite reads cannot detect rollback or guarantee cross-database atomicity.
    """
    if approved is not True or not callable(halt_check):
        raise PermissionError('explicit worker admission consent required')
    if type(ticket) is not dict:
        raise ValueError('invalid advisory ticket')
    pinned = dict(ticket)
    _require_running(halt_check)
    open_staged_generate(frame, pinned, expected_body_sha256)
    store.require_reserved_ticket(pinned)
    _require_running(halt_check)
    claim_worker_binding(db, pinned, expected_body_sha256, approved=True, halted=False)
    _require_running(halt_check)
    require_active_worker_binding(db, pinned, expected_body_sha256)
    store.require_reserved_ticket(pinned)
    require_active_worker_binding(db, pinned, expected_body_sha256)
    _require_running(halt_check)


def _create_admitted_staged_worker(db, store, ticket, frame, expected_body_sha256, *,
                                    create_suspended, approved=None, halt_check=None):
    """Private owner-side bridge from durable admission to one creation callback.

    The trusted exclusive owner must supply a fixed suspended, contained
    creation operation and retain its original handles even on an exception.
    It must terminate, drain and quarantine on any failure. A callback return
    is not OS proof of creation, suspension, containment or server drain.
    Never retry a consumed slot. No runtime entry point or authority is granted.
    """
    if approved is not True or not callable(halt_check):
        raise PermissionError('explicit worker creation consent required')
    if not callable(create_suspended) or type(ticket) is not dict:
        raise TypeError('owned creation operation and ticket required')
    pinned = dict(ticket)
    consume_staged_worker_admission(db, store, pinned, frame, expected_body_sha256,
                                    approved=True, halt_check=halt_check)
    _require_running(halt_check)
    create_suspended()
    _require_running(halt_check)
    require_active_worker_binding(db, pinned, expected_body_sha256)
    store.require_reserved_ticket(pinned)
    require_active_worker_binding(db, pinned, expected_body_sha256)
    _require_running(halt_check)
