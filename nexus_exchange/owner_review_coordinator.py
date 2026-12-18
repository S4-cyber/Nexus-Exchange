"""Compose local review consent, session lifetime and durable role state.

Trusted desktop coordinator only. The identity callback must independently
verify fresh authentication and return an opaque login identifier and the
role generation captured at authentication; it must never relabel stale
logins. The runtime callback must sample exclusive, healthy, idle runtime
ownership, returning None on uncertainty. Neither callback may come from
agents. This is a review match, not atomic action admission or dispatch.
"""
from dataclasses import dataclass
from time import monotonic_ns

from .owner_authorization_epoch import OwnerAuthorizationEpoch
from .owner_review_consent import OwnerReviewConsent
from .owner_session_lifecycle import OwnerAdmission, OwnerSessionLifecycle
from .sam_registration_consent import _hex

_DENIED = 'OWNER_ADMISSION_UNAVAILABLE'


@dataclass(frozen=True, slots=True)
class AuthenticatedOwner:
    """Observation from a trusted authenticator, not proof on its own."""
    subject_id: str
    login_id: str
    auth_revision: int


class OwnerReviewCoordinator:
    """One local review session, pinned to one authenticated login.

    A provider must independently authenticate and issue a fresh login ID.
    Durable claims prevent reuse within a role generation. Repeated samples
    detect observed drift, not an atomic cross-store snapshot. Never
    use a review match as authority for a side effect. No credentials stored.
    """
    def __init__(self, epoch, identity, runtime, *, clock=monotonic_ns):
        if type(epoch) is not OwnerAuthorizationEpoch:
            raise PermissionError(_DENIED)
        self._epoch = epoch
        self._identity = identity
        self._runtime = runtime
        self._login = None
        self._session = OwnerSessionLifecycle(self._admission, clock=clock)
        self._consent = OwnerReviewConsent(self._session.current, clock=clock)

    def _identity_values(self):
        value = self._identity()
        if type(value) is not AuthenticatedOwner:
            raise PermissionError(_DENIED)
        subject, login, generation = value.subject_id, value.login_id, value.auth_revision
        if (not _hex(subject, 32) or not _hex(login, 32)
                or type(generation) is not int or not 1 <= generation <= 1_000_000_000):
            raise PermissionError(_DENIED)
        return subject, login, generation

    def _runtime_revision(self):
        value = self._runtime()
        if type(value) is not int or not 1 <= value <= 1_000_000_000:
            raise PermissionError(_DENIED)
        return value

    def _admission(self):
        identity = self._identity_values()
        subject, login, generation = identity
        if self._login is not None and self._login != identity:
            raise PermissionError(_DENIED)
        if self._epoch.current(subject) != (generation, True):
            raise PermissionError(_DENIED)
        runtime = self._runtime_revision()
        if (self._identity_values() != identity or self._runtime_revision() != runtime
                or self._epoch.current(subject) != (generation, True)):
            raise PermissionError(_DENIED)
        if self._login is None:
            # Commit before issuing a session. Later failure must not revive a login.
            self._epoch.claim_login(subject, expected=generation, login=login)
            self._login = identity
        elif not self._epoch.login_is_claimed(subject, expected=generation, login=login):
            raise PermissionError(_DENIED)
        return OwnerAdmission(subject, generation, runtime)

    def start(self):
        return self._session.start()

    def prepare(self, scope):
        return self._consent.prepare(scope)

    def confirm(self, token, *, scope, confirmed=None):
        return self._consent.confirm(token, scope=scope, confirmed=confirmed)

    def require_preview_current(self):
        """Recheck pending consent at the enclosing preview return boundary."""
        self._consent.require_preview_current()

    def require_current(self):
        """Recheck live local session at the enclosing runtime return boundary."""
        if self._session.current() is None:
            raise PermissionError(_DENIED)

    def logout(self):
        self._session.logout()
        self._consent.cancel()
