"""Review-only one-attempt cancellation signal for an exclusive worker owner.

This is not a durable halt, authority check, handle operation, or worker drain.
The trusted owner must maintain durable halt separately, poll before and after
blocking operations, and terminate/observe its exact job on cancellation.
No reset is offered; a new latch is only for a separately admitted attempt.
"""
from threading import Event, current_thread


class _CancellationLatch:
    def __init__(self, durable_halt):
        if not callable(durable_halt):
            raise TypeError('durable halt callback required')
        self._owner = current_thread()
        self._event = Event()
        self._durable_halt = durable_halt
        self._polling = False

    def request(self):
        """Any cooperating thread may request stop, without touching handles."""
        self._event.set()

    def halted(self):
        """Only the owner may poll the trusted durable state; fail closed.

        A false result is a point-in-time observation, not a launch lease.
        A request arriving after the final observation still needs owner
        polling and cleanup. This cannot interrupt a blocked callback.
        """
        if current_thread() is not self._owner:
            raise PermissionError('worker cancellation owner required')
        if self._polling:
            self.request()
            return True
        if self._event.is_set():
            return True
        self._polling = True
        try:
            if self._durable_halt() is not False:
                self.request()
        except Exception:
            self.request()
        except BaseException:
            self.request()
            raise
        finally:
            self._polling = False
        return self._event.is_set()
