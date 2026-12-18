"""One-shot local session lifetime, not an identity provider or action permit.

Only a trusted owner coordinator may construct this object. Its admission
callback must independently verify the current owner role, fresh authentication,
revocation generation and exclusive healthy RuntimeGuard state on every read;
return None on uncertainty. A new instance requires a new authenticated login.
No passwords, provider tokens, persistent login or network operations here.
"""
from dataclasses import dataclass
from secrets import token_hex
from threading import current_thread
from time import monotonic_ns

from .owner_review_consent import OwnerSession
from .sam_registration_consent import _hex

LIFETIME_NS = 300_000_000_000
_DENIED = 'OWNER_SESSION_UNAVAILABLE'


@dataclass(frozen=True, slots=True)
class OwnerAdmission:
    """Trusted provider observation, never standalone proof of identity."""
    subject_id: str
    auth_revision: int
    runtime_revision: int


class OwnerSessionLifecycle:
    """One session per instance; expiry, drift, logout and faults are terminal.

    Local review only. No persistent revocation store or actual authentication
    is supplied. The coordinator must serialize state updates and work admission;
    a returned snapshot is not authority for a later action.
    """
    def __init__(self, admission, *, clock=monotonic_ns):
        self._owner = current_thread()
        self._admission = admission
        self._clock = clock
        self._attempted = False
        self._active = None
        self._busy = False

    def _require_owner(self):
        if current_thread() is not self._owner or self._busy:
            raise PermissionError(_DENIED)

    def _read(self):
        value = self._admission()
        if type(value) is not OwnerAdmission:
            raise PermissionError(_DENIED)
        subject, auth, runtime = value.subject_id, value.auth_revision, value.runtime_revision
        if not _hex(subject, 32) or any(type(n) is not int or not 1 <= n <= 1_000_000_000
                                       for n in (auth, runtime)):
            raise PermissionError(_DENIED)
        return subject, auth, runtime

    def _stamp(self):
        stamp = self._clock()
        if type(stamp) is not int or stamp < 0:
            raise PermissionError(_DENIED)
        return stamp

    @staticmethod
    def _session(values, sid):
        return OwnerSession(values[0], sid, values[1], values[2])

    def start(self):
        """Issue once from fresh trusted state; never accept caller identity."""
        self._require_owner()
        if self._attempted:
            raise PermissionError(_DENIED)
        self._attempted = True
        self._busy = True
        try:
            # Sample before admission, but do not skip the trusted one-use
            # login claim on a clock fault. No session can then be issued.
            try:
                created = self._stamp()
            except Exception:
                created = None
            values = self._read()
            if created is None:
                raise PermissionError(_DENIED)
            admitted = self._stamp()
            if not 0 <= admitted - created < LIFETIME_NS:
                raise PermissionError(_DENIED)
            sid = token_hex(16)
            stamp = self._stamp()
            if stamp < admitted or not 0 <= stamp - created < LIFETIME_NS:
                raise PermissionError(_DENIED)
            if not _hex(sid, 32) or self._read() != values:
                raise PermissionError(_DENIED)
            checked = self._stamp()
            if not created <= stamp <= checked or checked - created >= LIFETIME_NS:
                raise PermissionError(_DENIED)
            session = self._session(values, sid)
            self._active = values, sid, created, checked
            return session
        except Exception:
            raise PermissionError(_DENIED) from None
        finally:
            self._busy = False

    def current(self):
        """Return a fresh snapshot or None; never revive a denied session."""
        self._require_owner()
        active, self._active = self._active, None
        if active is None:
            return None
        self._busy = True
        try:
            values, sid, created, last = active
            # Check entry before invoking any potentially slow admission callback.
            entered = self._stamp()
            if entered < last or not 0 <= entered - created < LIFETIME_NS:
                return None
            before = self._read()
            stamp = self._stamp()
            if stamp < entered or not 0 <= stamp - created < LIFETIME_NS:
                return None
            if before != values or self._read() != values:
                return None
            checked = self._stamp()
            if checked < stamp or not 0 <= checked - created < LIFETIME_NS:
                return None
            session = self._session(values, sid)
            self._active = values, sid, created, checked
            return session
        except Exception:
            return None
        finally:
            self._busy = False

    def logout(self):
        """Invalidate this instance even if no session was issued yet."""
        self._require_owner()
        self._attempted = True
        self._active = None
