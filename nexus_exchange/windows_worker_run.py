"""Review-only owner-side orchestration of one already-bound job member.

The trusted owner retains all original handles and supplies the exact bound
resume/exit closures, a nonblocking direct-child exit observation, and its
one-attempt cancellation latch. No native imports, process creation, ledger
mutation or permission grant. Deadlines cannot interrupt blocked callbacks.
The owner must close its handles and quarantine uncertain cleanup separately.
"""
from threading import current_thread
from time import monotonic_ns, sleep


class WorkerRunDenied(PermissionError):
    pass


def _validate_budgets(timeout_ms, drain_ms):
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 300000:
        raise ValueError('invalid worker runtime budget')
    if type(drain_ms) is not int or not 1 <= drain_ms <= 5000:
        raise ValueError('invalid worker drain budget')


class _BoundWorkerRun:
    @classmethod
    def bind_created_member(cls, *, job, process_handle, thread_handle, contains,
                            resume, exited, latch, timeout_ms, drain_ms=5000):
        """Bind both observers and activation to one owner-held created member.

        The owner supplies original creation handles and trusted native callbacks;
        this does not verify primary-thread identity, process suspension or grant
        authority. A failed binding requires owner cleanup, never a new launch.
        """
        from .windows_worker_job import _Job
        from .windows_worker_cancel import _CancellationLatch

        _validate_budgets(timeout_ms, drain_ms)
        if type(job) is not _Job or type(latch) is not _CancellationLatch:
            raise TypeError('owned job and cancellation latch required')
        job._require_owner()
        if latch._owner is not current_thread():
            raise WorkerRunDenied('WORKER_RUN_DENIED')
        if (type(thread_handle) is not int or thread_handle <= 0
                or thread_handle == process_handle):
            raise ValueError('distinct original primary-thread handle required')
        if not all(callable(cb) for cb in (contains, resume, exited)):
            raise TypeError('bound worker callbacks required')
        observe = job._bind_exit_observer(process_handle, exited=exited)
        launch = job._bind_created_resume(process_handle, thread_handle,
                                          contains=contains, resume=resume,
                                          halt_check=latch.halted)
        return cls(job=job, launch=launch, observe=observe,
                   exited=lambda: exited(process_handle), latch=latch,
                   timeout_ms=timeout_ms, drain_ms=drain_ms)

    def __init__(self, *, job, launch, observe, exited, latch, timeout_ms,
                 drain_ms=5000):
        _validate_budgets(timeout_ms, drain_ms)
        if not all(callable(cb) for cb in (launch, observe, exited, latch.halted)):
            raise TypeError('bound worker callbacks required')
        self._owner = current_thread()
        self._job = job
        self._launch = launch
        self._observe = observe
        self._exited = exited
        self._latch = latch
        self._timeout_ms = timeout_ms
        self._drain_ms = drain_ms
        self._used = False
        self._finished = False
        self._drained = False
        self._inspecting = False
        self._staged_send = None

    def _attach_staged_send(self, *, frame, ticket, expected_body_sha256,
                            write_chunk, close_writer, timeout_ms=5000):
        """Attach one validated sender before use, on the exclusive owner thread.

        The caller owns the writer and the exact created member. A failed
        transfer leaves closure/reconciliation to that owner after termination;
        this is not native pipe creation, authenticated delivery or authority.
        """
        from .ollama_stage_send import _StagedSender

        if current_thread() is not self._owner or self._used or self._staged_send is not None:
            raise WorkerRunDenied('WORKER_STAGE_BIND_DENIED')
        guard = None
        sender = _StagedSender(frame=frame, ticket=ticket,
            expected_body_sha256=expected_body_sha256, write_chunk=write_chunk,
            close_writer=close_writer, halt_check=lambda: guard is None or guard(),
            timeout_ms=timeout_ms)

        def transfer(running_guard):
            nonlocal guard
            guard = running_guard
            try:
                sender.send(approved=True)
            finally:
                guard = None

        self._staged_send = transfer

    def _poll(self, *, approved):
        last = monotonic_ns()
        deadline = last + self._timeout_ms * 1_000_000

        def expired():
            nonlocal last
            now = monotonic_ns()
            if now < last:
                raise WorkerRunDenied('WORKER_CLOCK_INVALID')
            last = now
            return now >= deadline

        def halted():
            return self._latch.halted() is not False

        if approved is not True:
            raise WorkerRunDenied('WORKER_CONSENT_REQUIRED')
        if halted():
            return 'CANCELLED'
        if expired():
            return 'TIMED_OUT'
        self._launch(approved=True)
        if self._staged_send is not None:
            if halted():
                return 'CANCELLED'
            if expired():
                return 'TIMED_OUT'
            transfer, self._staged_send = self._staged_send, None
            # Every sender guard includes the original runtime budget and the
            # same latch used by launch and exit polling. Ambiguous send errors
            # go through the existing unconditional termination/drain path.
            transfer(lambda: halted() or expired())
        while True:
            if halted():
                return 'CANCELLED'
            if expired():
                return 'TIMED_OUT'
            exited = self._exited()
            if type(exited) is not bool:
                raise WorkerRunDenied('WORKER_EXIT_STATE_INVALID')
            if halted():
                return 'CANCELLED'
            if expired():
                return 'TIMED_OUT'
            if exited:
                return 'EXIT_OBSERVED'
            sleep(min(0.025, (deadline - last) / 1_000_000_000))

    def run(self, *, approved=None):
        """Consume once; even errors require termination and fresh drain checks.

        Result labels describe local observations only, not success of the
        child's work, verified inference or authority to release a ledger.
        A caller must never retry this lifecycle or treat errors as drain proof.
        """
        if current_thread() is not self._owner or self._used:
            raise WorkerRunDenied('WORKER_RUN_DENIED')
        self._used = True
        try:
            return self._run_once(approved=approved)
        finally:
            self._staged_send = None
            self._finished = True

    def _run_once(self, *, approved):
        try:
            try:
                result = self._poll(approved=approved)
            except WorkerRunDenied:
                raise
            except Exception:
                raise WorkerRunDenied('WORKER_RUN_FAILED') from None
        finally:
            try:
                self._job.terminate()
                # Job accounting may reach zero before the process handle signals.
                # Use one bounded drain interval for both observations.
                self._job.wait_empty(self._drain_ms, exited=self._exited)
                if self._observe() is not True:
                    raise WorkerRunDenied('WORKER_DRAIN_UNCONFIRMED')
                self._drained = True
            except Exception:
                raise WorkerRunDenied('WORKER_DRAIN_UNCONFIRMED') from None
        if self._latch.halted() is not False:
            return 'CANCELLED'
        return result

    def _require_drained(self):
        """Fresh owner-only observation after the one-shot run has unwound.

        Not a receipt or authorization to release persistent records. A failed
        fresh observation permanently quarantines this instance.
        """
        if (current_thread() is not self._owner or not self._finished
                or not self._drained or self._inspecting):
            raise WorkerRunDenied('WORKER_DRAIN_UNCONFIRMED')
        self._inspecting = True
        try:
            if self._observe() is not True:
                raise WorkerRunDenied('WORKER_DRAIN_UNCONFIRMED')
        except BaseException:
            self._drained = False
            raise
        finally:
            self._inspecting = False
