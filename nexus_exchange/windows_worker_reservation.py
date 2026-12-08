"""Review-only reservation binding for an already contained Windows worker.

The trusted owner must hold exclusive runtime and database ownership, retain
original creation handles, and clean up on binding failure. Reads across the
marker and ledger are not a distributed transaction or an execution grant.
No process creation, marker clearing, ledger writes, or model inference.
"""
from . import advisory_launch_marker as marker
from .advisory_attempts import AdvisoryAttemptStore
from .windows_worker_cancel import _CancellationLatch
from .windows_worker_run import _BoundWorkerRun


def _bind_reserved_member(*, marker_db, store, ticket, halt_check, job,
                          process_handle, thread_handle, contains, resume,
                          exited, timeout_ms, drain_ms=5000):
    """Bind one exact reservation to each owner-thread halt observation.

    A changed, missing, terminal, or unreadable reservation latches cancellation.
    The owner must separately reconcile durable state after verified cleanup;
    neither a successful run nor cancellation permits releasing the marker.
    This cooperative check cannot interrupt blocking database/native callbacks.
    """
    if type(store) is not AdvisoryAttemptStore or type(ticket) is not dict:
        raise TypeError('owned advisory store and ticket required')
    if not callable(halt_check):
        raise TypeError('durable halt callback required')
    pinned = dict(ticket)
    token = pinned.get('reservation_id')

    def stopped():
        if halt_check() is not False:
            return True
        marker.require_armed(marker_db, token)
        store.require_reserved_ticket(pinned)
        marker.require_armed(marker_db, token)
        return False

    latch = _CancellationLatch(stopped)
    runner = _BoundWorkerRun.bind_created_member(
        job=job, process_handle=process_handle, thread_handle=thread_handle,
        contains=contains, resume=resume, exited=exited, latch=latch,
        timeout_ms=timeout_ms, drain_ms=drain_ms)
    return runner, latch
