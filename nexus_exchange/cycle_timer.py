"""Single pending Scout timer, owned by the desktop event-loop thread."""


class CycleTimer:
    """Reject duplicate arms and ignore callbacks from cancelled generations.

    The injected after/cancel functions must obey Tk's asynchronous, owner-thread
    contract. This object does not grant runtime authority or schedule workers itself.
    """
    def __init__(self, after, after_cancel):
        self._after = after
        self._after_cancel = after_cancel
        self._ticket = None
        self._handle = None

    @property
    def pending(self):
        return self._ticket is not None

    def schedule(self, delay_ms, callback):
        if type(delay_ms) is not int or delay_ms < 1 or not callable(callback):
            raise ValueError("positive timer delay and callback required")
        if self.pending:
            raise RuntimeError("Scout cycle timer already pending")
        ticket = object()
        self._ticket = ticket

        def fire():
            if self._ticket is not ticket:
                return
            self._ticket = None
            self._handle = None
            callback()

        try:
            self._handle = self._after(delay_ms, fire)
        except BaseException:
            self._ticket = None
            self._handle = None
            raise

    def cancel(self):
        handle = self._handle
        # Invalidate first: even a failed cancellation cannot admit stale work.
        self._ticket = None
        self._handle = None
        if handle is not None:
            self._after_cancel(handle)
