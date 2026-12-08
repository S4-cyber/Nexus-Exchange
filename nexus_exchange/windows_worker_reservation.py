"""Review-only reservation binding for an already contained Windows worker.

The trusted owner must hold exclusive runtime and database ownership, retain
original creation handles, and clean up on binding failure. Reads across the
marker and ledger are not a distributed transaction or an execution grant.
No process creation, marker clearing, ledger writes, or model inference.
"""
from threading import current_thread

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


def _bind_reserved_member_with_recovery(*, marker_db, store, ticket,
                                        halt_check, **worker):
    """Bind a read-only, halted drain inspection to the same owned attempt.

    Requires original handles and an exclusive trusted owner throughout.
    No durable mutation, release authority, crash proof or atomic cross-store
    snapshot is provided. A restart without original handles stays quarantined.
    """
    if type(ticket) is not dict:
        raise TypeError('owned advisory ticket required')
    pinned = dict(ticket)
    runner, latch = _bind_reserved_member(marker_db=marker_db, store=store,
        ticket=pinned, halt_check=halt_check, **worker)
    token = pinned.get('reservation_id')
    owner = current_thread()
    inspecting = False

    def inspect():
        nonlocal inspecting
        if current_thread() is not owner or inspecting:
            raise PermissionError('advisory recovery inspection denied')
        inspecting = True
        try:
            # Check owner and completed drain before accessing either database.
            runner._require_drained()
            if halt_check() is not True:
                raise PermissionError('halted advisory recovery inspection required')
            if marker_db.execute("SELECT file<>'' FROM pragma_database_list "
                                 "WHERE seq=0 AND name='main'").fetchone() != (1,):
                raise PermissionError('durable advisory recovery marker required')
            marker.require_armed(marker_db, token)
            row = store.inspect_recovery_ticket(pinned, halted=True)
            runner._require_drained()
            if store.inspect_recovery_ticket(pinned, halted=True) != row:
                raise PermissionError('advisory recovery ledger changed')
            marker.require_armed(marker_db, token)
            if halt_check() is not True:
                raise PermissionError('halted advisory recovery inspection required')
            return dict(state=row['state'], attempt=row['attempt'],
                        historical_only=True, independently_verified=False,
                        execution_eligible=False, external_authority=False,
                        dispatch_enabled=False)
        finally:
            inspecting = False

    return runner, latch, inspect
