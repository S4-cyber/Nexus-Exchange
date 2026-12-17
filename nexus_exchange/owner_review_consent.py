"""Session-bound local review scaffolding; not authentication or dispatch.

The trusted coordinator must supply a fresh owner session from independently
verified identity, revocation and RuntimeGuard state, or None on any doubt.
Scope pins must be independently derived from the exact displayed task and
recipient/payload bytes. No agent-provided identity, permissions or pins.
"""
from dataclasses import dataclass
from hashlib import sha256
import json
from threading import current_thread
from time import monotonic_ns

from .governor import Action
from .sam_registration_consent import RegistrationConsent, _hex

_DENIED = 'OWNER_REVIEW_NOT_MATCHED'


@dataclass(frozen=True, slots=True)
class OwnerSession:
    subject_id: str
    session_id: str
    auth_revision: int
    runtime_revision: int


@dataclass(frozen=True, slots=True)
class ReviewScope:
    action: Action
    task_id: str
    recipient_sha256: str
    payload_sha256: str


def _session_values(session):
    if type(session) is not OwnerSession:
        raise PermissionError(_DENIED)
    subject, sid, auth, runtime = (session.subject_id, session.session_id,
                                    session.auth_revision, session.runtime_revision)
    if (not _hex(subject, 32) or not _hex(sid, 32)
            or any(type(x) is not int or not 1 <= x <= 1_000_000_000
                   for x in (auth, runtime))):
        raise PermissionError(_DENIED)
    return subject, sid, auth, runtime


def _scope_values(scope):
    if type(scope) is not ReviewScope:
        raise PermissionError(_DENIED)
    action, task, recipient, payload = (scope.action, scope.task_id,
                                        scope.recipient_sha256, scope.payload_sha256)
    if (type(action) is not Action or action not in (Action.DRAFT, Action.SIMULATE)
            or not _hex(task, 32) or not _hex(recipient, 64) or not _hex(payload, 64)):
        raise PermissionError(_DENIED)
    return action.value, task, recipient, payload


def _binding(session, scope):
    raw = json.dumps(['exchange-owner-local-review-v1', *session, *scope],
                     ensure_ascii=True, separators=(',', ':')).encode('ascii')
    return sha256(raw).hexdigest()


class OwnerReviewConsent:
    """One-use 30-second preview for draft/simulation review only.

    Reuses the existing local consent timer and burn-on-consume semantics.
    The session callback is trusted application code, not an authenticator.
    It must return None on halt, logout, expiry, or loss of owner privileges;
    session IDs/revisions must never be reused after revocation or restart.
    A match only describes this local review, never permits a side effect.
    No persistent receipt, runtime wiring, network, or credential storage.
    """
    def __init__(self, session, *, clock=monotonic_ns):
        self._owner = current_thread()
        self._session = session
        self._clock = clock
        self._pending = None
        self._busy = False

    def _require_owner(self):
        if current_thread() is not self._owner or self._busy:
            raise PermissionError(_DENIED)

    def _current(self):
        return _session_values(self._session())

    def cancel(self):
        self._require_owner()
        self._pending = None

    def prepare(self, scope):
        self._require_owner()
        self._pending = None
        self._busy = True
        try:
            values = _scope_values(scope)
            # Include initial session lookup in the same fixed consent lifetime.
            started_at = self._clock()
            if type(started_at) is not int or started_at < 0:
                raise PermissionError(_DENIED)
            session = self._current()

            def pinned_state():
                if self._current() != session:
                    raise PermissionError(_DENIED)
                return session[3]

            consent = RegistrationConsent(pinned_state, clock=self._clock)
            token = consent.prepare(values[1], _binding(session, values),
                                    _started_at=started_at)
            self._pending = consent, session
            return token
        except Exception:
            raise PermissionError(_DENIED) from None
        finally:
            self._busy = False

    def require_preview_current(self):
        """Recheck the original deadline and session without renewing the preview."""
        self._require_owner()
        pending, self._pending = self._pending, None
        if pending is None:
            raise PermissionError(_DENIED)
        self._busy = True
        try:
            pending[0].check_freshness()
            self._pending = pending
        except Exception:
            raise PermissionError(_DENIED) from None
        finally:
            self._busy = False

    def confirm(self, token, *, scope, confirmed=None):
        self._require_owner()
        pending, self._pending = self._pending, None
        if pending is None or confirmed is not True:
            raise PermissionError(_DENIED)
        self._busy = True
        try:
            consent, session = pending
            values = _scope_values(scope)
            consent.consume(token, task=values[1], binding=_binding(session, values),
                            confirmed=True)
            return dict(review_matched=True, external_authority=False,
                        dispatch_enabled=False)
        except Exception:
            raise PermissionError(_DENIED) from None
        finally:
            self._busy = False
