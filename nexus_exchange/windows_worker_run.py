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


class _BoundWorkerRun:
    def __init__(self, *, job, launch, observe, exited, latch, timeout_ms,
                 drain_ms=5000):
        if type(timeout_ms) is not int or not 1 <= timeout_ms <= 300000:
            raise ValueError('invalid worker runtime budget')
        if type(drain_ms) is not int or not 1 <= drain_ms <= 5000:
            raise ValueError('invalid worker drain budget')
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
            try:
                result = self._poll(approved=approved)
            except WorkerRunDenied:
                raise
            except Exception:
                raise WorkerRunDenied('WORKER_RUN_FAILED') from None
        finally:
            try:
                self._job.terminate()
                self._job.wait_empty(self._drain_ms)
                if self._observe() is not True:
                    raise WorkerRunDenied('WORKER_DRAIN_UNCONFIRMED')
            except Exception:
                raise WorkerRunDenied('WORKER_DRAIN_UNCONFIRMED') from None
        if self._latch.halted() is not False:
            return 'CANCELLED'
        return result
