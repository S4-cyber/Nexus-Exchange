"""Review-only bridge from one-use consent to sealed accounting, not dispatch.

Trusted owner coordinator and non-reentrant callbacks only. Quota assertion is
not independent proof. A committed claim consumes capacity; do not wire to UI
or workers until containment, recovery and provider authorization are reviewed.
"""
from threading import current_thread
from time import monotonic_ns

from .sam_registration_admission import preview_admission, reserve_and_claim
from .sam_registration_consent import RegistrationConsent, _hex, _LIFETIME_NS

_DENIED = 'SAM_PINNED_CONSENT_DENIED'


class PinnedRegistrationConsent:
    """One preview per owner thread; never retain raw entity or credential."""
    def __init__(self, budget, state, halt_check, *, clock=monotonic_ns):
        self._budget = budget
        self._state = state
        self._halt_check = halt_check
        self._clock = clock
        self._owner = current_thread()
        self._preview = None
        self._busy = False

    def _require_owner(self):
        if current_thread() is not self._owner or self._busy:
            raise PermissionError(_DENIED)

    def _sample(self):
        revision, stamp = self._state(), self._clock()
        if (type(revision) is not int or not 1 <= revision <= 1_000_000_000
                or type(stamp) is not int or stamp < 0
                or self._halt_check() is not False):
            raise PermissionError(_DENIED)
        return revision, stamp

    def cancel(self):
        self._require_owner()
        self._preview = None

    def prepare(self, uei, api_key, now):
        self._require_owner()
        self._preview = None
        self._busy = True
        try:
            revision, created = self._sample()
            pin = preview_admission(self._budget, uei, api_key, now)
            if not _hex(pin, 64):
                raise PermissionError(_DENIED)
            current, stamp = self._sample()
            if current != revision or not 0 <= stamp - created < _LIFETIME_NS:
                raise PermissionError(_DENIED)
            consent = RegistrationConsent(self._state, clock=self._clock)
            # The prefix is an internal slot identifier, not a ledger task ID.
            token = consent.prepare(pin[:32], pin)
            self._preview = consent, pin, revision, created
            return token
        except Exception:
            raise PermissionError(_DENIED) from None
        finally:
            self._busy = False

    def consume_and_claim(self, token, *, uei, api_key, now, confirmed=None,
                          quota_confirmed=None):
        self._require_owner()
        preview, self._preview = self._preview, None
        if preview is None or confirmed is not True or quota_confirmed is not True:
            raise PermissionError(_DENIED)
        consent, pin, revision, created = preview
        self._busy = True
        try:
            consent.consume(token, task=pin[:32], binding=pin, confirmed=True)
            current, stamp = self._sample()
            if current != revision or not 0 <= stamp - created < _LIFETIME_NS:
                raise PermissionError(_DENIED)

            def stopped():
                # Called inside the accounting transaction: no DB/state reads.
                stamp = self._clock()
                return (type(stamp) is not int or not 0 <= stamp - created < _LIFETIME_NS
                        or self._halt_check() is not False)

            # The original pin, never a refreshed one, is checked under lock.
            return reserve_and_claim(self._budget, uei, api_key, now, pin=pin,
                                     approved=True, quota_confirmed=True, halt_check=stopped)
        except Exception:
            raise PermissionError(_DENIED) from None
        finally:
            self._busy = False
