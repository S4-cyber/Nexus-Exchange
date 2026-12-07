"""Review-only job lifecycle policy; no native imports or recovery authority.

A future trusted exclusive coordinator must create the process suspended, assign its
handle before resume, and clean up an unassigned child itself. No public
caller-supplied PID, command, or job name is accepted by a runtime pathway.
"""
from threading import current_thread
from time import monotonic_ns, sleep

from nexus_exchange.windows_creation_admission import verify_created_member


class JobDenied(PermissionError):
    pass


def _wait_empty(query, timeout_ms, *, clock=monotonic_ns, pause=sleep):
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 5000:
        raise ValueError('invalid drain budget')
    last = clock()
    deadline = last + timeout_ms * 1_000_000
    while True:
        now = clock()
        if now < last or now >= deadline:
            raise JobDenied('JOB_DRAIN_DEADLINE')
        try:
            count = query()
        except Exception:
            raise JobDenied('JOB_QUERY_FAILED') from None
        last = clock()
        if last < now or last >= deadline:
            raise JobDenied('JOB_DRAIN_DEADLINE')
        if type(count) is not int or not 0 <= count <= 0xffffffff:
            raise JobDenied('JOB_QUERY_FAILED')
        if count == 0:
            return
        pause(min(0.025, (deadline - last) / 1_000_000_000))


class _Job:
    """Single trusted owner; neither thread safe nor an authentication boundary."""

    def __init__(self, api, handle):
        self._api = api
        self._handle = handle
        self._assigned = False
        self._terminated = False
        self._assignment_attempted = False
        self._created_process = None
        self._observing_exit = False
        self._recovery_bound = False

    def assign_suspended(self, process_handle):
        if (self._handle is None or self._assignment_attempted or
                type(process_handle) is not int or process_handle <= 0):
            raise JobDenied('JOB_ASSIGN_DENIED')
        self._assignment_attempted = True
        try:
            self._api.assign(self._handle, process_handle)
        except Exception:
            raise JobDenied('JOB_ASSIGN_FAILED') from None
        self._assigned = True

    def adopt_created_member(self, process_handle, *, contains):
        """Observe a creation-time member, without a second OS assignment.

        Trusted owner and synchronous callbacks only. A failed observation
        consumes the admission slot; the owner must close and clean up the job.
        Success enables only this local lifecycle, not execution or recovery.
        """
        if self._handle is None or self._assignment_attempted:
            raise JobDenied('JOB_ASSIGN_DENIED')
        self._assignment_attempted = True
        handle = self._handle
        try:
            verify_created_member(handle, process_handle, contains=contains,
                                  active=self._api.active)
        except Exception:
            raise JobDenied('JOB_CREATION_DENIED') from None
        if self._handle != handle:
            raise JobDenied('JOB_CREATION_DENIED')
        self._assigned = True
        self._created_process = process_handle

    def active(self):
        if self._handle is None or not self._assigned:
            raise JobDenied('JOB_NOT_ASSIGNED')
        try:
            count = self._api.active(self._handle)
        except Exception:
            raise JobDenied('JOB_QUERY_FAILED') from None
        if type(count) is not int or not 0 <= count <= 0xffffffff:
            raise JobDenied('JOB_QUERY_FAILED')
        return count

    def terminate(self):
        if self._handle is None or not self._assigned:
            raise JobDenied('JOB_NOT_ASSIGNED')
        try:
            self._api.terminate(self._handle)
        except Exception:
            raise JobDenied('JOB_TERMINATE_FAILED') from None
        self._terminated = True

    def wait_empty(self, timeout_ms):
        if self._handle is None or not self._terminated:
            raise JobDenied('JOB_TERMINATION_NOT_REQUESTED')
        _wait_empty(self.active, timeout_ms)

    def _bind_exit_observer(self, process_handle, *, exited):
        """Bind one private observer before termination, never a reusable grant.

        The trusted owner must call this during suspended creation setup, retain
        original handles and keep this job exclusive to one accounting attempt.
        This method cannot establish that the process is still suspended.
        """
        if (self._handle is None or not self._assigned or self._terminated
                or self._recovery_bound or self._observing_exit
                or type(process_handle) is not int or process_handle <= 0
                or process_handle != self._created_process or not callable(exited)):
            raise JobDenied('JOB_RECOVERY_BIND_DENIED')
        owner = current_thread()
        handle = self._handle
        self._recovery_bound = True

        def observe():
            if current_thread() is not owner or self._handle != handle:
                raise JobDenied('JOB_EXIT_UNCONFIRMED')
            return self.confirm_created_exit(process_handle, exited=exited)

        return observe

    def confirm_created_exit(self, process_handle, *, exited):
        """Fresh observation only, not a durable or authenticated recovery grant.

        The exclusive owner must retain both original handles without reuse
        and prevent new job membership. Exited is a trusted nonblocking native
        observation, not a user assertion. No result is cached.
        """
        if (self._observing_exit or self._handle is None or not self._terminated
                or type(process_handle) is not int or process_handle <= 0
                or process_handle != self._created_process):
            raise JobDenied('JOB_EXIT_UNCONFIRMED')
        handle = self._handle
        self._observing_exit = True
        try:
            if (exited(process_handle) is not True or self._handle != handle
                    or self.active() != 0 or self._handle != handle
                    or exited(process_handle) is not True or self._handle != handle):
                raise JobDenied('JOB_EXIT_UNCONFIRMED')
            return True
        except Exception:
            raise JobDenied('JOB_EXIT_UNCONFIRMED') from None
        finally:
            self._observing_exit = False

    def close(self):
        if self._handle is not None:
            try:
                self._api.close(self._handle)
            except Exception:
                raise JobDenied('JOB_CLOSE_FAILED') from None
            self._handle = None
