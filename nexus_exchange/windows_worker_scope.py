"""Review-only ownership scope for one admitted native advisory fixture.

The trusted owner supplies fixed native operations and retains original handles.
This is not a production launcher, OS sandbox, server drain, or authority grant.
"""
from threading import current_thread

from .ollama_staged_admission import _create_admitted_staged_worker
from .windows_worker_admitted import _bind_admitted_staged_member
from .windows_worker_run import WorkerRunDenied

_REQUIRED = frozenset({'job', 'process_handle', 'thread_handle', 'contains',
                       'resume', 'exited', 'timeout_ms', 'write_chunk', 'close_writer'})


class _AdmittedWorkerScope:
    """Single owner thread and one attempt, with mandatory cleanup on unwind.

    The creation callback must retain original resources even if it raises.
    Cleanup must independently terminate/drain any partial creation, close all
    original resources and quarantine uncertainty. Its True acknowledgment is
    not independent proof. The scope never clears or retries durable records.
    """

    def __init__(self, *, create_suspended, cleanup_owned):
        if not callable(create_suspended) or not callable(cleanup_owned):
            raise TypeError('owned creation and cleanup operations required')
        self._owner = current_thread()
        self._used = False
        self._create = create_suspended
        self._cleanup = cleanup_owned

    def run(self, *, marker_db, store, ticket, frame, expected_body_sha256,
            halt_check, approved=None, send_timeout_ms=5000):
        if current_thread() is not self._owner or self._used:
            raise WorkerRunDenied('WORKER_SCOPE_DENIED')
        self._used = True
        creation_fault = False
        try:
            if approved is not True or not callable(halt_check):
                raise WorkerRunDenied('WORKER_CONSENT_REQUIRED')
            if type(ticket) is not dict:
                raise TypeError('owned advisory ticket required')
            if type(send_timeout_ms) is not int or not 1 <= send_timeout_ms <= 5000:
                raise ValueError('invalid staged send budget')
            pinned = dict(ticket)
            worker = None
            creation_open = True
            creation_used = False

            def create_once():
                nonlocal worker, creation_used, creation_fault
                if current_thread() is not self._owner:
                    raise WorkerRunDenied('WORKER_CREATION_DENIED')
                if not creation_open or creation_used:
                    creation_fault = True
                    raise WorkerRunDenied('WORKER_CREATION_DENIED')
                creation_used = True
                created = self._create()
                if (type(created) is not dict or set(created) not in
                        (_REQUIRED, _REQUIRED | {'drain_ms'})):
                    raise WorkerRunDenied('WORKER_CREATION_INVALID')
                worker = dict(created)

            try:
                _create_admitted_staged_worker(marker_db, store, pinned, frame,
                    expected_body_sha256, create_suspended=create_once,
                    approved=True, halt_check=halt_check)
            finally:
                creation_open = False
            if creation_fault:
                raise WorkerRunDenied('WORKER_CREATION_PROTOCOL_FAULT')
            if worker is None:
                raise WorkerRunDenied('WORKER_CREATION_UNCONFIRMED')
            runner, _ = _bind_admitted_staged_member(marker_db=marker_db,
                store=store, ticket=pinned, frame=frame,
                expected_body_sha256=expected_body_sha256, halt_check=halt_check,
                approved=True, send_timeout_ms=send_timeout_ms, **worker)
            if creation_fault:
                raise WorkerRunDenied('WORKER_CREATION_PROTOCOL_FAULT')
            result = runner.run(approved=True)
            runner._require_drained()
        finally:
            try:
                if self._cleanup() is not True:
                    raise WorkerRunDenied('WORKER_OWNER_CLEANUP_UNCONFIRMED')
            except Exception:
                raise WorkerRunDenied('WORKER_OWNER_CLEANUP_UNCONFIRMED') from None
            finally:
                self._create = self._cleanup = None
        # A trusted owner-side callback must not turn a suppressed creation
        # protocol violation into a successful observation, even during cleanup.
        if creation_fault:
            raise WorkerRunDenied('WORKER_CREATION_PROTOCOL_FAULT')
        return result
