"""Offline consent bound to freshly authenticated canonical research scope."""
import hmac
from threading import current_thread
from time import monotonic_ns

from .sam_registration_consent import RegistrationConsent

_DENIED = 'SAM_CONSENT_NOT_MATCHED'


class CanonicalRegistrationConsent:
    """Trusted owner callbacks only; no stored raw inputs or dispatch authority.

    Scope is rederived at confirmation, not supplied by the caller. The
    ledger transaction ends before this receipt is returned: any future
    reservation must independently authenticate and recheck admission.
    """
    def __init__(self, scope, state, *, clock=monotonic_ns):
        self._owner = current_thread()
        self._scope = scope
        self._state = state
        self._clock = clock
        self._consent = None
        self._busy = False

    def _require_owner(self):
        if current_thread() is not self._owner or self._busy:
            raise PermissionError(_DENIED)

    def _revision(self):
        try:
            revision = self._state()
            if type(revision) is not int or not 1 <= revision <= 1_000_000_000:
                raise ValueError(_DENIED)
            return revision
        except Exception:
            raise PermissionError(_DENIED) from None

    def _pinned_revision(self, expected):
        revision = self._revision()
        if revision != expected:
            raise PermissionError(_DENIED)
        return revision

    def _derive(self, uei, api_key, *, expected_revision=None):
        try:
            revision = (self._revision() if expected_revision is None
                        else self._pinned_revision(expected_revision))
            result = self._scope(uei, api_key)
            if (type(result) is not dict or set(result) != {
                    'task', 'binding', 'external_authority', 'dispatch_enabled'}
                    or result['external_authority'] is not False
                    or result['dispatch_enabled'] is not False):
                raise PermissionError(_DENIED)
            self._pinned_revision(revision)
            return result['task'], result['binding'], revision
        except Exception:
            raise PermissionError(_DENIED) from None

    def prepare(self, uei, api_key):
        self._require_owner()
        self._consent = None
        # Hold the guard through scope, state and clock callbacks.
        self._busy = True
        try:
            task, binding, revision = self._derive(uei, api_key)
            # Bind the preview to the revision under which scope was derived,
            # including both state samples surrounding the monotonic clock.
            consent = RegistrationConsent(lambda: self._pinned_revision(revision),
                                          clock=self._clock)
            token = consent.prepare(task, binding)
            self._consent = (consent, revision, token)
            return token
        finally:
            self._busy = False

    def consume(self, token, *, uei, api_key, confirmed=None):
        self._require_owner()
        pending, self._consent = self._consent, None
        if pending is None or confirmed is not True:
            raise PermissionError(_DENIED)
        consent, revision, expected_token = pending
        # Denied owner attempts burn the preview before any scope access.
        if (type(token) is not str or len(token) != 32 or not token.isascii()
                or not hmac.compare_digest(token, expected_token)):
            raise PermissionError(_DENIED)
        self._busy = True
        try:
            consent.check_freshness()
            task, binding, _ = self._derive(uei, api_key, expected_revision=revision)
            return consent.consume(token, task=task, binding=binding, confirmed=confirmed)
        finally:
            self._busy = False
