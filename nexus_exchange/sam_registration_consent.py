"""Offline one-use consent preview; never a network or commercial permit.

The trusted owner coordinator must supply the current durable runtime revision
only when exclusive, healthy, idle and not halted. It must advance that
revision on every halt/resume and invalidate previews on other scope changes.
RuntimeGuard uses this helper for an offline preview only. No ledger, UI or
transport integration grants authority.
"""
import hmac
import re
import secrets
from threading import current_thread
from time import monotonic_ns

_LIFETIME_NS = 30_000_000_000
_DENIED = 'SAM_CONSENT_NOT_MATCHED'


def _hex(value, width):
    return type(value) is str and len(value) == width and re.fullmatch(r'[0-9a-f]+', value) is not None


class RegistrationConsent:
    """Keep at most one preview, scoped to a task, request and runtime revision.

    Only the creating thread can prepare, cancel or consume. All owner consume
    attempts burn the preview, including mismatches. No persistence, no raw
    request fields, no credential storage, and no authority from the receipt.
    Callbacks must belong to the trusted coordinator, never an agent or worker.
    """
    def __init__(self, state, *, clock=monotonic_ns):
        self._owner = current_thread()
        self._state = state
        self._clock = clock
        self._preview = None
        self._busy = False

    def _require_owner(self):
        if current_thread() is not self._owner or self._busy:
            raise PermissionError(_DENIED)

    def _sample(self, preview=None, *, started_at=None):
        self._busy = True
        try:
            # Charge the first state read to the fixed deadline too. Reject
            # expired or regressed entry before invoking the coordinator.
            entered = self._clock()
            if type(entered) is not int or entered < 0:
                raise ValueError(_DENIED)
            created = entered if preview is None else preview[4]
            if preview is None and started_at is not None:
                if type(started_at) is not int or started_at < 0:
                    raise ValueError(_DENIED)
                created = started_at
            last = created if preview is None else preview[5]
            if entered < last or not 0 <= entered - created < _LIFETIME_NS:
                raise ValueError(_DENIED)
            revision, stamp = self._state(), self._clock()
            if (type(revision) is not int or not 1 <= revision <= 1_000_000_000
                    or (preview is not None and revision != preview[3])
                    or type(stamp) is not int or stamp < entered
                    or not 0 <= stamp - created < _LIFETIME_NS):
                raise ValueError(_DENIED)
            # Recheck runtime state after the clock callback, then time again.
            current = self._state()
            checked = self._clock()
            if (type(current) is not int or current != revision
                    or type(checked) is not int or checked < stamp
                    or not 0 <= checked - created < _LIFETIME_NS):
                raise ValueError(_DENIED)
            return revision, entered, checked
        except Exception:
            raise PermissionError(_DENIED) from None
        finally:
            self._busy = False

    def prepare(self, task, binding, *, _started_at=None):
        """Trusted enclosing coordinator may shorten, never extend, the deadline."""
        self._require_owner()
        self._preview = None
        if not _hex(task, 32) or not _hex(binding, 64):
            raise PermissionError(_DENIED)
        revision, stamp, checked = self._sample(started_at=_started_at)
        created = stamp if _started_at is None else _started_at
        if checked - created >= _LIFETIME_NS:
            raise PermissionError(_DENIED)
        token = secrets.token_hex(16)
        self._preview = (token, task, binding, revision, created, checked)
        return token

    def cancel(self):
        self._require_owner()
        self._preview = None

    def _fresh_stamp(self, preview):
        old_revision, created, last_checked = preview[3:]
        revision, stamp, checked = self._sample(preview)
        if (revision != old_revision or stamp < last_checked
                or not 0 <= checked - created < _LIFETIME_NS):
            raise PermissionError(_DENIED)
        return checked

    def check_freshness(self):
        """Preflight only; burn on denial, never renew or return authority."""
        self._require_owner()
        preview, self._preview = self._preview, None
        if preview is None:
            raise PermissionError(_DENIED)
        stamp = self._fresh_stamp(preview)
        self._preview = (*preview[:-1], stamp)

    def consume(self, token, *, task, binding, confirmed=None):
        self._require_owner()
        preview, self._preview = self._preview, None
        if (preview is None or confirmed is not True or not _hex(token, 32)
                or not _hex(task, 32) or not _hex(binding, 64)):
            raise PermissionError(_DENIED)
        expected, old_task, old_binding = preview[:3]
        if not (hmac.compare_digest(token, expected) and task == old_task
                and hmac.compare_digest(binding, old_binding)):
            raise PermissionError(_DENIED)
        self._fresh_stamp(preview)
        return {'consent_matched': True, 'external_authority': False,
                'dispatch_enabled': False}
