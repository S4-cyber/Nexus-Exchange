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
                          exited, timeout_ms, drain_ms=5000,
                          _claim_body_sha256=None):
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
    if _claim_body_sha256 is not None:
        marker._validate(_claim_body_sha256)

    def check_reservation():
        if _claim_body_sha256 is None:
            marker.require_armed(marker_db, token)
        else:
            from .ollama_armed import inspect_armed_dispatch
            receipt = inspect_armed_dispatch(marker_db, pinned)
            if (receipt['state'] != 'CLAIM_RECORDED'
                    or receipt['body_sha256'] != _claim_body_sha256):
                raise PermissionError('exact advisory dispatch claim required')

    def stopped():
        if halt_check() is not False:
            return True
        check_reservation()
        store.require_reserved_ticket(pinned)
        check_reservation()
        return _claim_body_sha256 is not None and halt_check() is not False

    latch = _CancellationLatch(stopped)
    runner = _BoundWorkerRun.bind_created_member(
        job=job, process_handle=process_handle, thread_handle=thread_handle,
        contains=contains, resume=resume, exited=exited, latch=latch,
        timeout_ms=timeout_ms, drain_ms=drain_ms)
    return runner, latch


def _bind_claimed_member(*, marker_db, store, ticket, halt_check,
                         prepared_body, **worker):
    """Bind a claimed Ollama request digest to each owner-thread halt poll.

    The caller must exclusively own the single acquired claim, the original
    handles and exact immutable bytes staged for that worker. A matching
    receipt cannot prove that the worker received those bytes, was launched
    only once, or that a separate server has drained. No claim acquisition,
    transmission, persistence change or authority is provided here.
    """
    from hashlib import sha256
    from .ollama_request import MAX_GENERATE_BYTES

    if type(prepared_body) is not bytes or not 1 <= len(prepared_body) <= MAX_GENERATE_BYTES:
        raise ValueError('bounded immutable claimed request body required')
    return _bind_reserved_member(marker_db=marker_db, store=store, ticket=ticket,
        halt_check=halt_check, _claim_body_sha256=sha256(prepared_body).hexdigest(),
        **worker)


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


def _bind_claimed_member_with_recovery(*, marker_db, store, ticket, halt_check,
                                     prepared_body, **worker):
    """Inspect the same claimed attempt only after fresh owner-held drain.

    Local child drain is not Ollama server drain. The returned historical
    receipt never authorizes cleanup, replay, inference, or commercial action.
    Original handles and exclusive ownership remain caller obligations.
    """
    from hashlib import sha256
    from .ollama_recovery import inspect_claimed_recovery

    if type(ticket) is not dict:
        raise TypeError('owned advisory ticket required')
    pinned = dict(ticket)
    runner, latch = _bind_claimed_member(marker_db=marker_db, store=store,
        ticket=pinned, halt_check=halt_check, prepared_body=prepared_body, **worker)
    digest = sha256(prepared_body).hexdigest()
    owner = current_thread()
    inspecting = False

    def inspect():
        nonlocal inspecting
        if current_thread() is not owner or inspecting:
            raise PermissionError('advisory recovery inspection denied')
        inspecting = True
        try:
            runner._require_drained()
            if halt_check() is not True:
                raise PermissionError('halted advisory recovery inspection required')
            report = inspect_claimed_recovery(marker_db, store, pinned, halted=True)
            if report['claim_state'] != 'CLAIM_RECORDED' or report['body_sha256'] != digest:
                raise PermissionError('exact advisory dispatch claim required')
            runner._require_drained()
            if inspect_claimed_recovery(marker_db, store, pinned, halted=True) != report:
                raise PermissionError('advisory recovery records changed')
            if halt_check() is not True:
                raise PermissionError('halted advisory recovery inspection required')
            return report
        finally:
            inspecting = False

    return runner, latch, inspect


def _bind_staged_claimed_member(*, marker_db, store, ticket, halt_check,
                                frame, expected_body_sha256, write_chunk,
                                close_writer, send_timeout_ms=5000,
                                with_recovery=False, **worker):
    """Attach an exact acquired frame to one existing claimed worker lifecycle.

    The same durable claim and halt latch guard resume and every send. The
    exclusive owner must supply independent pins and the original writer and
    handles, close/terminate after failure, and never recreate the attempt.
    This does not prove authenticated delivery or server drain; no new
    process creation, claim acquisition, model call or authority is provided.
    With recovery enabled, also return the same runner's halted read-only
    inspection; it does not establish separate model-server drain.
    """
    from .ollama_staging import open_staged_generate

    if type(with_recovery) is not bool:
        raise TypeError('explicit recovery selection required')
    if type(ticket) is not dict:
        raise TypeError('owned advisory ticket required')
    if not callable(write_chunk) or not callable(close_writer):
        raise TypeError('owned staged writer callbacks required')
    if type(send_timeout_ms) is not int or not 1 <= send_timeout_ms <= 5000:
        raise ValueError('invalid staged send budget')
    pinned = dict(ticket)
    body = open_staged_generate(frame, pinned, expected_body_sha256)
    bind = _bind_claimed_member_with_recovery if with_recovery else _bind_claimed_member
    bound = bind(marker_db=marker_db, store=store,
        ticket=pinned, halt_check=halt_check, prepared_body=body, **worker)
    bound[0]._attach_staged_send(frame=frame, ticket=pinned,
        expected_body_sha256=expected_body_sha256, write_chunk=write_chunk,
        close_writer=close_writer, timeout_ms=send_timeout_ms)
    return bound
