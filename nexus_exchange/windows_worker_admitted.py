"""Review-only binding of a consumed admission to an existing worker.

The trusted owner still owns original handles and the exact writer, and must
terminate, drain and quarantine on any binding failure. This is not creation,
exclusive runtime ownership, a cross-database transaction or server drain.
"""
from .advisory_attempts import AdvisoryAttemptStore
from .ollama_binding_recovery import require_active_worker_binding
from .ollama_staging import open_staged_generate, _require_running
from .windows_worker_reservation import _bind_staged_claimed_member


def _bind_admitted_staged_member(*, marker_db, store, ticket, halt_check,
                                 frame, expected_body_sha256, write_chunk,
                                 close_writer, approved=None,
                                 send_timeout_ms=5000, **worker):
    """Require the consumed exact binding at bind time and on every halt poll.

    The one-shot runner's existing latch, resume and sender use the same
    guard. An absent or changed record is a stop, not permission to recreate
    a worker. Historical claim-only paths are not upgraded implicitly. This
    does not authenticate halt state, detect rollback or confer authority.
    """
    if approved is not True or not callable(halt_check):
        raise PermissionError('explicit admitted worker consent required')
    if type(store) is not AdvisoryAttemptStore or type(ticket) is not dict:
        raise TypeError('owned advisory store and ticket required')
    pinned = dict(ticket)
    open_staged_generate(frame, pinned, expected_body_sha256)

    def stopped():
        if halt_check() is not False:
            return True
        require_active_worker_binding(marker_db, pinned, expected_body_sha256)
        store.require_reserved_ticket(pinned)
        require_active_worker_binding(marker_db, pinned, expected_body_sha256)
        return halt_check() is not False

    _require_running(stopped)
    return _bind_staged_claimed_member(marker_db=marker_db, store=store,
        ticket=pinned, halt_check=stopped, frame=frame,
        expected_body_sha256=expected_body_sha256, write_chunk=write_chunk,
        close_writer=close_writer, send_timeout_ms=send_timeout_ms,
        with_recovery=False, **worker)
