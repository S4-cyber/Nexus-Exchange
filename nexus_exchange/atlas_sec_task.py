"""Owner-thread handoff for one explicitly approved SEC metadata read.

No UI calls from the worker, no new executor, no retries. The desktop must
reserve its shared work slot until poll returns a terminal outcome and call
cancel on every selection change, hide, close or halt. This is not a sandbox.
"""
from dataclasses import dataclass
from threading import Event, get_ident

from . import atlas_sec_provider as provider


@dataclass(frozen=True, slots=True)
class SecTaskOutcome:
    state: str
    result: provider.SecProviderReview | None = None


def _allowed(check, expected):
    try:
        return check() is expected
    except Exception:
        return False


def _read_once(path, preview, cancelled, halt_check):
    def blocked():
        return cancelled.is_set() or not _allowed(halt_check, False)

    if blocked():
        return None
    return provider.review_fetched_sec_evidence(compiled_archive_path=path,
        selected_receipt=preview.receipt, organization_key=preview.organization_key,
        declared_cik=preview.declared_cik, requester_organization=preview.requester_organization,
        requester_email=preview.requester_email, approved=True, halt_check=blocked)


class SecProviderTask:
    """Single submission; poll and cancel only from the creating owner thread.

    halt_check must be thread-safe and must never access UI widgets. owner_current
    is evaluated only by the owner and must exclude this task's own busy slot.
    The caller owns admission, scheduling, shutdown and actual consent.
    """
    def __init__(self, *, executor, preview, compiled_archive_path, approved=None,
                 halt_check, owner_current):
        if approved is not True or not _allowed(halt_check, False) or not _allowed(owner_current, True):
            raise PermissionError('ATLAS_SEC_TASK_DENIED')
        if type(preview) is not provider.SecConsentPreview or compiled_archive_path is None:
            raise ValueError('ATLAS_SEC_TASK_SCOPE_INVALID')
        checked = provider.prepare_sec_provider_consent(selected_receipt=preview.receipt,
            organization_key=preview.organization_key, declared_cik=preview.declared_cik,
            requester_organization=preview.requester_organization, requester_email=preview.requester_email)
        if checked != preview:
            raise ValueError('ATLAS_SEC_TASK_SCOPE_INVALID')
        self._owner = get_ident()
        self._cancelled = Event()
        self._halt = halt_check
        self._current = owner_current
        self._scope = (preview.receipt.opportunity_key, preview.receipt.manifest_sha256,
                       preview.receipt.observation_sha256, preview.organization_key,
                       preview.role, preview.endpoint)
        if not self._active():
            raise PermissionError('ATLAS_SEC_TASK_DENIED')
        self._future = executor.submit(_read_once, compiled_archive_path, checked, self._cancelled, halt_check)

    def _assert_owner(self):
        if get_ident() != self._owner:
            raise RuntimeError('ATLAS_SEC_TASK_OWNER_REQUIRED')

    def _active(self):
        return (not self._cancelled.is_set() and _allowed(self._halt, False)
                and _allowed(self._current, True))

    def cancel(self):
        self._assert_owner()
        self._cancelled.set()
        if self._future is not None:
            self._future.cancel()

    def poll(self):
        self._assert_owner()
        future = self._future
        if future is None:
            return SecTaskOutcome('CONSUMED')
        if not self._active():
            self.cancel()
        if not future.done():
            return SecTaskOutcome('PENDING')
        self._future = None
        if not self._active():
            return SecTaskOutcome('DISCARDED')
        try:
            result = future.result()
            if (type(result) is not provider.SecProviderReview or
                    (result.opportunity_key, result.manifest_sha256, result.observation_sha256,
                     result.organization_key, result.role, result.source_url) != self._scope):
                return SecTaskOutcome('REJECTED')
        except Exception:
            return SecTaskOutcome('REJECTED')
        if not self._active():
            self._cancelled.set()
            return SecTaskOutcome('DISCARDED')
        return SecTaskOutcome('COMPLETE', result)
