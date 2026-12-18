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


def _wait_empty(query, timeout_ms, *, clock=monotonic_ns, pause=sleep, exited=None):
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 5000:
        raise ValueError('invalid drain budget')
    if exited is not None and not callable(exited):
        raise TypeError('exit observation must be callable')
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
            if exited is None:
                return
            try:
                signaled = exited()
            except Exception:
                raise JobDenied('JOB_EXIT_UNCONFIRMED') from None
            observed = clock()
            if observed < last or observed >= deadline:
                raise JobDenied('JOB_DRAIN_DEADLINE')
            last = observed
            if type(signaled) is not bool:
                raise JobDenied('JOB_EXIT_UNCONFIRMED')
            if signaled:
                return
        pause(min(0.025, (deadline - last) / 1_000_000_000))


class _Job:
    """Single trusted owner; neither thread safe nor an authentication boundary.

    All handle access stays on the creating thread. Other threads must signal
    the coordinator rather than closing, terminating, or observing the job.
    """

    def __init__(self, api, handle):
        self._api = api
        self._handle = handle
        self._assigned = False
        self._terminated = False
        self._assignment_attempted = False
        self._created_process = None
        self._observing_exit = False
        self._recovery_bound = False
        self._owner = current_thread()
        self._resume_bound = False
        self._close_uncertain = False

    def _require_owner(self):
        if current_thread() is not self._owner:
            raise JobDenied('JOB_OWNER_REQUIRED')

    def assign_suspended(self, process_handle):
        self._require_owner()
        if (self._handle is None or self._assignment_attempted or
                type(process_handle) is not int or process_handle <= 0):
            raise JobDenied('JOB_ASSIGN_DENIED')
        self._assignment_attempted = True
        handle = self._handle
        try:
            self._api.assign(handle, process_handle)
        except Exception:
            raise JobDenied('JOB_ASSIGN_FAILED') from None
        if self._handle != handle:
            raise JobDenied('JOB_ASSIGN_FAILED')
        self._assigned = True

    def adopt_created_member(self, process_handle, *, contains):
        """Observe a creation-time member, without a second OS assignment.

        Trusted owner and synchronous callbacks only. A failed observation
        consumes the admission slot; the owner must close and clean up the job.
        Success enables only this local lifecycle, not execution or recovery.
        """
        self._require_owner()
        if self._handle is None or self._assignment_attempted:
            raise JobDenied('JOB_ASSIGN_DENIED')
        self._assignment_attempted = True
        handle = self._handle
        def guarded(callback, *args):
            if self._handle != handle:
                raise JobDenied('JOB_CREATION_DENIED')
            value = callback(*args)
            if self._handle != handle:
                raise JobDenied('JOB_CREATION_DENIED')
            return value

        try:
            verify_created_member(
                handle, process_handle,
                contains=lambda *args: guarded(contains, *args),
                active=lambda *args: guarded(self._api.active, *args),
            )
        except Exception:
            raise JobDenied('JOB_CREATION_DENIED') from None
        if self._handle != handle:
            raise JobDenied('JOB_CREATION_DENIED')
        self._assigned = True
        self._created_process = process_handle

    def active(self):
        self._require_owner()
        if self._handle is None or not self._assigned:
            raise JobDenied('JOB_NOT_ASSIGNED')
        handle = self._handle
        try:
            count = self._api.active(handle)
        except Exception:
            raise JobDenied('JOB_QUERY_FAILED') from None
        if self._handle != handle:
            raise JobDenied('JOB_QUERY_FAILED')
        if type(count) is not int or not 0 <= count <= 0xffffffff:
            raise JobDenied('JOB_QUERY_FAILED')
        return count

    def terminate(self):
        self._require_owner()
        if self._handle is None or not self._assigned:
            raise JobDenied('JOB_NOT_ASSIGNED')
        handle = self._handle
        try:
            self._api.terminate(handle)
        except Exception:
            raise JobDenied('JOB_TERMINATE_FAILED') from None
        if self._handle != handle:
            raise JobDenied('JOB_TERMINATE_FAILED')
        self._terminated = True

    def wait_empty(self, timeout_ms, *, exited=None):
        """Wait for zero job members and, if supplied, the bound child signal."""
        self._require_owner()
        if self._handle is None or not self._terminated:
            raise JobDenied('JOB_TERMINATION_NOT_REQUESTED')
        handle = self._handle
        _wait_empty(self.active, timeout_ms, exited=exited)
        if self._handle != handle:
            raise JobDenied('JOB_EXIT_UNCONFIRMED')

    def _bind_exit_observer(self, process_handle, *, exited):
        """Bind one private observer before termination, never a reusable grant.

        The trusted owner must call this during suspended creation setup, retain
        original handles and keep this job exclusive to one accounting attempt.
        This method cannot establish that the process is still suspended.
        """
        self._require_owner()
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

    def _bind_created_resume(self, process_handle, thread_handle, *, contains,
                             resume, halt_check):
        """Bind one private, owner-thread resume attempt for a created member.

        The coordinator must retain the original primary-thread handle from
        suspended creation, bind its exit observer first, and exclusively own
        all callbacks and handles. The resume callback returns the native
        previous suspend count (exactly one required). A denial, exception or
        ambiguous return requires owner cleanup, never another resume attempt.
        This is not native process creation, suspension attestation, a runtime
        entry point, or an authenticated approval/containment boundary.
        """
        if (current_thread() is not self._owner or self._handle is None
                or not self._assigned or self._terminated or not self._recovery_bound
                or self._resume_bound or self._observing_exit
                or type(process_handle) is not int or process_handle <= 0
                or process_handle != self._created_process
                or type(thread_handle) is not int or thread_handle <= 0
                or not all(callable(cb) for cb in (contains, resume, halt_check))):
            raise JobDenied('JOB_RESUME_DENIED')
        handle = self._handle
        self._resume_bound = True
        used = False

        def live():
            if (current_thread() is not self._owner or self._handle != handle
                    or not self._assigned or self._terminated):
                raise JobDenied('JOB_RESUME_DENIED')

        def running():
            live()
            if halt_check() is not False:
                raise JobDenied('JOB_RESUME_DENIED')
            live()

        def membership(job, process):
            live()
            value = contains(job, process)
            live()
            return value

        def active(job):
            live()
            value = self._api.active(job)
            live()
            return value

        def launch(*, approved=None):
            nonlocal used
            if current_thread() is not self._owner or used:
                raise JobDenied('JOB_RESUME_DENIED')
            used = True
            try:
                if approved is not True:
                    raise JobDenied('JOB_RESUME_DENIED')
                running()
                verify_created_member(handle, process_handle, contains=membership,
                                      active=active)
                running()
            except Exception:
                raise JobDenied('JOB_RESUME_DENIED') from None
            try:
                previous = resume(thread_handle)
                if type(previous) is not int or previous != 1:
                    raise JobDenied('JOB_RESUME_UNCONFIRMED')
                running()
            except Exception:
                raise JobDenied('JOB_RESUME_UNCONFIRMED') from None

        return launch

    def confirm_created_exit(self, process_handle, *, exited):
        """Fresh observation only, not a durable or authenticated recovery grant.

        The exclusive owner must retain both original handles without reuse
        and prevent new job membership. Exited is a trusted nonblocking native
        observation, not a user assertion. No result is cached.
        """
        self._require_owner()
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
        """Consume the owned handle before a potentially ambiguous OS close.

        Never retry an uncertain close: the numeric handle may have been
        released and recycled. The coordinator must retain quarantine and
        independently reconcile the original process; this is not drain proof.
        """
        self._require_owner()
        if self._close_uncertain:
            raise JobDenied('JOB_CLOSE_UNCONFIRMED')
        if self._handle is None:
            return
        handle = self._handle
        self._close_uncertain = True
        self._handle = None
        try:
            self._api.close(handle)
        except Exception:
            raise JobDenied('JOB_CLOSE_FAILED') from None
        # BaseException also leaves the handle consumed and uncertainty set.
        self._close_uncertain = False
