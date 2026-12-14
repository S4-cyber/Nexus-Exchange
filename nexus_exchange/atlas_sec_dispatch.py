"""Owner-side reservation for one Atlas SEC task on the shared desktop executor.

No requester data, network calls, extra executor, retries or UI access here.
The root event loop polls even when the originating workspace is destroyed.
"""
from threading import get_ident

from .atlas_sec_task import SecProviderTask, SecTaskOutcome


def _exact(check, expected):
    try:
        return check() is expected
    except Exception:
        return False


class SecTaskDispatcher:
    def __init__(self, *, executor, other_busy, halt_check):
        self._owner = get_ident()
        self._executor = executor
        self._other_busy = other_busy
        self._halt = halt_check
        self._closed = False
        self._starting = False
        self._polling = False
        self._task = None
        self._current = None
        self._deliver = None
        self._cancelled = False

    def _assert_owner(self):
        if get_ident() != self._owner:
            raise RuntimeError('ATLAS_SEC_DISPATCH_OWNER_REQUIRED')

    def pending(self):
        self._assert_owner()
        return self._starting or self._task is not None

    def start(self, *, preview, compiled_archive_path, approved=None, owner_current, deliver):
        self._assert_owner()
        if self._closed or self.pending() or approved is not True:
            raise PermissionError('ATLAS_SEC_DISPATCH_DENIED')
        self._starting = True
        try:
            if (not callable(deliver) or not _exact(self._other_busy, False)
                    or not _exact(self._halt, False) or not _exact(owner_current, True)
                    or self._closed):
                raise PermissionError('ATLAS_SEC_DISPATCH_DENIED')
            task = SecProviderTask(executor=self._executor, preview=preview,
                compiled_archive_path=compiled_archive_path, approved=True,
                halt_check=self._halt, owner_current=owner_current)
            self._task, self._current, self._deliver = task, owner_current, deliver
            self._cancelled = False
            if not self._active():
                self.cancel()
        finally:
            self._starting = False

        def cancel_this():
            self._assert_owner()
            if self._task is task:
                self.cancel()
        return cancel_this

    def _active(self):
        return (not self._closed and not self._cancelled and _exact(self._halt, False)
                and _exact(self._current, True) and not self._closed and not self._cancelled)

    def cancel(self):
        self._assert_owner()
        if self._task is not None and not self._cancelled:
            self._cancelled = True
            self._task.cancel()

    def close(self):
        self._assert_owner()
        self._closed = True
        self.cancel()

    def poll(self):
        self._assert_owner()
        if self._polling or self._starting:
            return 'PENDING'
        if self._task is None:
            return 'IDLE'
        self._polling = True
        try:
            if not self._active():
                self.cancel()
            outcome = self._task.poll()
            if outcome.state == 'PENDING':
                return 'PENDING'
            if not self._active():
                outcome = SecTaskOutcome('DISCARDED')
            deliver = self._deliver
            self._task = self._current = self._deliver = None
            if not self._closed:
                try:
                    deliver(outcome)
                except Exception:
                    return 'DELIVERY_FAILED'
            return outcome.state
        finally:
            self._polling = False
