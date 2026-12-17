"""Review-only owner confirmation for terminal SAM recovery; never dispatch.

Callbacks are trusted, bounded, non-reentrant and must not access the ledger
while a transaction is held. The coordinator must hold exclusive halt, advance
its revision on every relevant state transition, and independently prove stable
process-tree closure. In claim-bound mode, contained receives the exact private
receipt tuple and must observe the associated worker, never another worker.
This is not human authentication or OS containment.
"""
import hmac
import secrets
from threading import current_thread
from time import monotonic_ns

from .sam_registration_recovery import _claim_identity, preview_interruption, recover_interruption
from .windows_worker_job import _Job

_DENIED = 'SAM_RECOVERY_CONSENT_DENIED'
_LIFETIME_NS = 30_000_000_000


class RecoveryConsent:
    def __init__(self, budget, state, halted, contained, *, clock=monotonic_ns, claimed_attempt=None):
        self._claimed_attempt = _claim_identity(claimed_attempt)
        self._budget, self._state = budget, state
        self._halted, self._contained, self._clock = halted, contained, clock
        self._owner = current_thread()
        self._busy = False
        self._pending = None

    @staticmethod
    def for_owned_job(budget, state, halted, *, job, process_handle, exited,
                      claimed_attempt, clock=monotonic_ns):
        """Compose one exact creation-time job and private accounting receipt.

        Trusted owner setup only, before worker termination (and before resume
        by caller contract). No lookup by PID or replacement observer. The
        caller must establish the receipt-to-worker association and exclusive
        halt; this is not a native launcher, durable proof or dispatch permit.
        """
        try:
            attempt = _claim_identity(claimed_attempt)
            if attempt is None or type(job) is not _Job:
                raise PermissionError(_DENIED)
            observe = job._bind_exit_observer(process_handle, exited=exited)

            def contained(receipt):
                return _claim_identity(receipt) == attempt and observe() is True

            return RecoveryConsent(budget, state, halted, contained, clock=clock,
                                   claimed_attempt=attempt)
        except Exception:
            raise PermissionError(_DENIED) from None

    def _require_owner(self):
        if current_thread() is not self._owner or self._busy:
            raise PermissionError(_DENIED)

    def cancel(self):
        self._require_owner()
        self._pending = None

    @staticmethod
    def _within(created, previous, tick):
        return (type(tick) is int and previous <= tick
                and 0 <= tick - created < _LIFETIME_NS)

    def _sample(self, created, entered):
        revision, stamp = self._state(), self._clock()
        if (type(revision) is not int or not 1 <= revision <= 1_000_000_000
                or not self._within(created, entered, stamp)
                or self._halted() is not True):
            raise PermissionError(_DENIED)
        checked = self._clock()
        if not self._within(created, stamp, checked):
            raise PermissionError(_DENIED)
        return revision, checked

    def _checks(self, revision, created, checked):
        last = checked
        denied = False

        def valid():
            nonlocal last, denied
            if denied:
                return False
            # Reject expiry or rollback before invoking either coordinator
            # callback. Every observed failure is terminal for this preview.
            denied = True
            entered = self._clock()
            if not self._within(created, last, entered):
                return False
            try:
                current, tick = self._sample(created, entered)
            except PermissionError:
                return False
            if current != revision:
                return False
            last = tick
            denied = False
            return True

        return valid

    def prepare(self, now):
        self._require_owner()
        self._pending = None
        self._busy = True
        try:
            created = self._clock()
            if type(created) is not int or created < 0:
                raise PermissionError(_DENIED)
            revision, checked = self._sample(created, created)
            valid = self._checks(revision, created, checked)
            attempt = self._claimed_attempt
            preview = dict(preview_interruption(self._budget, now, halted_check=valid,
                                                claimed_attempt=attempt))
            # Generate the token before the final admission sample so that
            # entropy latency or observed state drift cannot issue a preview.
            token = secrets.token_hex(16)
            if (type(token) is not str or len(token) != 32
                    or any(c not in '0123456789abcdef' for c in token)
                    or not valid()):
                raise PermissionError(_DENIED)
            self._pending = token, preview, valid, attempt
            return dict(token=token, open_state=preview['open_state'],
                        external_authority=False, dispatch_enabled=False)
        except Exception:
            self._pending = None
            raise PermissionError(_DENIED) from None
        finally:
            self._busy = False

    def consume(self, token, now, *, confirmed=None):
        self._require_owner()
        pending, self._pending = self._pending, None
        if (pending is None or confirmed is not True or type(token) is not str
                or len(token) != 32 or not token.isascii()
                or not hmac.compare_digest(token, pending[0])):
            raise PermissionError(_DENIED)
        _, preview, valid, attempt = pending
        self._busy = True
        try:
            def contained():
                observed = self._contained() if attempt is None else self._contained(attempt)
                return observed is True and valid()

            if not valid() or not contained():
                raise PermissionError(_DENIED)
            return recover_interruption(self._budget, preview, now, approved=True,
                                        halted_check=valid, containment_check=contained,
                                        claimed_attempt=attempt)
        except Exception:
            raise PermissionError(_DENIED) from None
        finally:
            self._busy = False
