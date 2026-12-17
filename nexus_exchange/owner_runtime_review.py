"""Runtime-owned local review session; no dispatch or authentication provider."""
from contextlib import contextmanager
from hashlib import sha256
from secrets import token_hex
import sqlite3

from . import governor
from .owner_review_consent import ReviewScope
from .owner_authorization_epoch import (OwnerAuthorizationEpoch, _check_epoch_path,
                                        _observe_owner_store)
from .owner_passphrase import OwnerPassphraseStore, _check_credential_path
from .owner_review_coordinator import AuthenticatedOwner, OwnerReviewCoordinator

OWNER_AUTHORIZATION_DB = 'owner-authorization.sqlite3'
OWNER_PASSPHRASE_DB = 'owner-passphrase.sqlite3'
_DENIED = 'OWNER_RUNTIME_REVIEW_UNAVAILABLE'


class OwnerRuntimeReview:
    """Mixin for RuntimeGuard, not a standalone authority or agent interface.

    The trusted desktop controller must independently authenticate the owner
    and supply a fresh identity observation callback. Provision the fixed
    private authorization store explicitly; missing state is never recreated.
    Other owner operations conservatively invalidate this session. A match
    remains local review metadata, not atomic admission or execution authority.
    """
    @contextmanager
    def _owner_review_operation(self):
        self._require_owner(preserve_sam_consent=True, preserve_owner_review=True)
        if self._owner_review_busy or self._sam_consent_busy:
            raise PermissionError(_DENIED)
        self._sam_consent = None
        self._owner_review_busy = True
        try:
            yield
        finally:
            self._owner_review_busy = False

    def _require_legacy_review_layout(self):
        """Refuse ambiguous legacy/atomic storage; never migrate or repair."""
        try:
            for name in ('owner-atomic.sqlite3', 'owner-atomic.sqlite3-journal',
                         'owner-atomic.sqlite3-wal', 'owner-atomic.sqlite3-shm',
                         'owner-atomic.plan.dpapi'):
                try:
                    (self._directory / name).lstat()
                except FileNotFoundError:
                    continue
                raise PermissionError(_DENIED)
        except (OSError, ValueError):
            raise PermissionError(_DENIED) from None

    def _check_owner_review(self, coordinator):
        self._require_legacy_review_layout()
        if self._owner_review is not coordinator or self._faulted or self.is_set():
            raise PermissionError(_DENIED)

    def _issue_owner_review(self, epoch, identity, *, expected_revision=None):
        """Called only within the exclusive owner review operation."""
        def runtime():
            self._check_owner_review(coordinator)
            revision = self._sam_consent_revision(preserve_owner_review=True)
            self._check_owner_review(coordinator)
            if expected_revision is not None and revision != expected_revision:
                raise PermissionError(_DENIED)
            return revision

        coordinator = OwnerReviewCoordinator(epoch, identity, runtime)
        self._owner_review = coordinator
        self._owner_review_kind = None
        coordinator.start()
        self._check_owner_review(coordinator)
        coordinator.require_current()
        self._check_owner_review(coordinator)
        return dict(local_review_session=True, external_authority=False,
                    dispatch_enabled=False)

    def start_owner_review(self, identity):
        """Start one local session using a trusted authenticator callback."""
        with self._owner_review_operation():
            self._owner_review = None
            try:
                self._require_legacy_review_layout()
                path = self._directory / OWNER_AUTHORIZATION_DB
                epoch = OwnerAuthorizationEpoch(path)

                def observe():
                    try:
                        return _observe_owner_store(path, _check_epoch_path)
                    except (OSError, ValueError):
                        raise PermissionError(_DENIED) from None

                storage_pin = observe()

                def observed_identity():
                    self._require_legacy_review_layout()
                    if observe() != storage_pin:
                        raise PermissionError(_DENIED)
                    value = identity()
                    self._require_legacy_review_layout()
                    if observe() != storage_pin:
                        raise PermissionError(_DENIED)
                    return value

                return self._issue_owner_review(epoch, observed_identity)
            except BaseException:
                self._owner_review = None
                raise

    def _owner_review_store_snapshot(self):
        """Observe both fixed store identities; not an atomic or ACL proof."""
        return (
            _observe_owner_store(self._directory / OWNER_AUTHORIZATION_DB, _check_epoch_path),
            _observe_owner_store(self._directory / OWNER_PASSPHRASE_DB, _check_credential_path),
        )

    def _start_owner_review_with_passphrase(self, subject, passphrase):
        """Private candidate: verify and immediately consume a fresh login.

        Fixed, explicitly provisioned stores only. No UI exposure until
        trusted enrollment, recovery and OS storage protection are reviewed.
        The retained callback contains the opaque login and storage identities,
        never the passphrase.
        A successful review session is not authority to perform any action.
        """
        with self._owner_review_operation():
            marker = object()
            self._owner_review = marker
            try:
                revision = self._sam_consent_revision(preserve_owner_review=True)
                self._check_owner_review(marker)
                epoch = OwnerAuthorizationEpoch(self._directory / OWNER_AUTHORIZATION_DB)
                store = OwnerPassphraseStore(self._directory / OWNER_PASSPHRASE_DB)
                storage_pin = self._owner_review_store_snapshot()
                generation = store.verify_for_epoch(epoch, subject, passphrase)
                self._check_owner_review(marker)
                if self._owner_review_store_snapshot() != storage_pin:
                    raise PermissionError(_DENIED)
                identity = AuthenticatedOwner(subject, token_hex(16), generation)
                if self._sam_consent_revision(preserve_owner_review=True) != revision:
                    raise PermissionError(_DENIED)
                self._check_owner_review(marker)
                def observed_identity():
                    self._require_legacy_review_layout()
                    if self._owner_review_store_snapshot() != storage_pin:
                        raise PermissionError(_DENIED)
                    return identity

                return self._issue_owner_review(epoch, observed_identity,
                                                expected_revision=revision)
            except BaseException:
                self._owner_review = None
                raise

    def _require_review_policy(self, action):
        if (type(action) is not governor.Action
                or action not in (governor.Action.DRAFT, governor.Action.SIMULATE)):
            raise PermissionError(_DENIED)
        self._require_offline_policy(action)

    def _require_offline_policy(self, action):
        decision = governor.decide(action, halted=self.is_set())
        if (type(decision) is not governor.Decision or decision.allowed is not True
                or decision.external_authority is not False or decision.reason != 'OFFLINE_ONLY'):
            raise PermissionError(_DENIED)

    def _saved_rfq_snapshot(self, ids, coordinator, evidence_path=None):
        """Read existing history and bind the exact local rendering, never a send."""
        from .evidence import fingerprint
        from .operator_recipients import render_correspondence
        from .operator_scenarios import OperatorScenario
        try:
            scenario = OperatorScenario(self._directory, halt_check=self.is_set)
            draft, recipient = scenario._thread_scope(*ids)
            text = render_correspondence(draft, recipient, halted=self.is_set())
            domain = b'nexus-saved-rfq-review-v1\0'
            if evidence_path is not None:
                reference = recipient['evidence_reference']
                self._require_offline_policy(governor.Action.RESEARCH_LOCAL)
                # Rendering may outlive the login. Recheck before opening the
                # selected document, including on the final readback.
                coordinator.require_current()
                self._check_owner_review(coordinator)
                observed = fingerprint(evidence_path, halted=self.is_set(), halt_check=self.is_set)
                self._require_offline_policy(governor.Action.RESEARCH_LOCAL)
                if observed != reference or scenario._thread_scope(*ids) != (draft, recipient):
                    raise PermissionError(_DENIED)
                text += ('\n\nSelected file matches the saved evidence bytes.\n'
                         + reference + '\nRecipient identity and permission to contact remain unverified.')
                domain = b'nexus-evidence-rfq-review-v1\0'
            # The full recipient ID also commits to evidence, draft and plan.
            task = sha256(domain + draft['draft_id'].encode('ascii')).hexdigest()[:32]
            scope = ReviewScope(governor.Action.DRAFT, task, recipient['recipient_id'],
                                sha256(text.encode('utf-8')).hexdigest())
            return scope, text
        except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, OverflowError):
            raise PermissionError(_DENIED) from None

    def _owner_review_call(self, *, preparing, scope=None, rfq=None, token=None, confirmed=None,
                           selection=None):
        with self._owner_review_operation():
            coordinator = self._owner_review
            if coordinator is None:
                raise PermissionError(_DENIED)
            try:
                self._check_owner_review(coordinator)
                saved = rfq is not None
                kind = 'evidence' if selection is not None else ('saved' if saved else 'generic')
                if not preparing and (self._owner_review_kind != kind or confirmed is not True):
                    raise PermissionError(_DENIED)
                evidence_path = None
                if selection is not None:
                    evidence_path, selected = selection
                    if not saved or selected is not True or evidence_path is None:
                        raise PermissionError(_DENIED)
                if not saved and type(scope) is not ReviewScope:
                    raise PermissionError(_DENIED)
                action = governor.Action.DRAFT if saved else scope.action
                self._require_review_policy(action)
                if saved:
                    coordinator.require_current()
                    self._check_owner_review(coordinator)
                    scope, text = self._saved_rfq_snapshot(rfq, coordinator, evidence_path)
                    self._check_owner_review(coordinator)
                if preparing:
                    result = coordinator.prepare(scope)
                    self._owner_review_kind = kind
                else:
                    result = coordinator.confirm(token, scope=scope, confirmed=confirmed)
                self._check_owner_review(coordinator)
                coordinator.require_current()
                if saved:
                    self._check_owner_review(coordinator)
                    if self._saved_rfq_snapshot(rfq, coordinator, evidence_path) != (scope, text):
                        raise PermissionError(_DENIED)
                    coordinator.require_current()
                    result = (dict(token=result, text=text, external_authority=False,
                                   dispatch_enabled=False) if preparing else result)
                    result.update(historical_only=True, send_enabled=False)
                    if selection is not None:
                        result.update(byte_match=True, recipient_verified=False,
                                      contact_permission_verified=False, independently_verified=False,
                                      execution_eligible=False)
                self._require_review_policy(action)
                # Rendering and the final policy observation occur outside the
                # consent timer. Withhold expired previews or a late observed
                # revocation rather than returning misleading local metadata.
                if preparing:
                    coordinator.require_preview_current()
                else:
                    coordinator.require_current()
                self._check_owner_review(coordinator)
                return result
            except BaseException:
                # No retry with the same consumed login after a failed review.
                self._owner_review = None
                raise

    def prepare_owner_review(self, scope):
        """Prepare exact local draft/simulation review; never dispatch."""
        return self._owner_review_call(preparing=True, scope=scope)

    def confirm_owner_review(self, token, *, scope, confirmed=None):
        """Consume the preview and return local review metadata only."""
        return self._owner_review_call(preparing=False, scope=scope, token=token,
                                       confirmed=confirmed)

    def _prepare_saved_rfq_review(self, *, plan_id, draft_id, recipient_id):
        """Trusted controller only. Display the returned historical text verbatim."""
        return self._owner_review_call(preparing=True, rfq=(plan_id, draft_id, recipient_id))

    def _confirm_saved_rfq_review(self, token, *, plan_id, draft_id, recipient_id, confirmed=None):
        """Reopen selected history and match one local preview without acknowledgment."""
        return self._owner_review_call(preparing=False, rfq=(plan_id, draft_id, recipient_id),
                                       token=token, confirmed=confirmed)

    def _prepare_evidence_rfq_review(self, *, plan_id, draft_id, recipient_id,
                                     evidence_path, selected=None):
        """Trusted controller only. Require explicit selection and display the entire text."""
        return self._owner_review_call(preparing=True, rfq=(plan_id, draft_id, recipient_id),
                                       selection=(evidence_path, selected))

    def _confirm_evidence_rfq_review(self, token, *, plan_id, draft_id, recipient_id,
                                     evidence_path, selected=None, confirmed=None):
        """Recheck the selected bytes for this one local review. No path is retained."""
        return self._owner_review_call(preparing=False, rfq=(plan_id, draft_id, recipient_id),
                                       selection=(evidence_path, selected), token=token,
                                       confirmed=confirmed)

    def logout_owner_review(self):
        """Discard the runtime's session without changing durable role state."""
        with self._owner_review_operation():
            coordinator, self._owner_review = self._owner_review, None
            if coordinator is not None:
                coordinator.logout()
