"""Real RuntimeGuard integration; synthetic owner identity, no live actions."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
import os
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from nexus_exchange.governor import Action
from nexus_exchange.owner_authorization_epoch import OwnerAuthorizationEpoch
from nexus_exchange.owner_review_consent import ReviewScope
from nexus_exchange.owner_review_coordinator import AuthenticatedOwner, OwnerReviewCoordinator
from nexus_exchange.owner_runtime_review import OWNER_AUTHORIZATION_DB
from nexus_exchange.runtime_guard import RuntimeGuard

NOW = datetime(2026, 12, 11, tzinfo=timezone.utc)


class OwnerRuntimeReviewTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.guard = RuntimeGuard(self.root, clock=lambda: NOW)
        self.addCleanup(self.guard.close)
        self.path = self.root / OWNER_AUTHORIZATION_DB
        self.epoch = OwnerAuthorizationEpoch(self.path)
        self.subject = 'a' * 32
        self.login = 'b' * 32
        self.scope = ReviewScope(Action.DRAFT, 'c'*32, 'd'*64, 'e'*64)

    def identity(self):
        return AuthenticatedOwner(self.subject, self.login, 2)

    def provision(self):
        self.epoch.initialize(self.subject)
        self.epoch.change(self.subject, expected=1, enabled=True)

    def start(self):
        self.provision()
        self.guard.resume()
        self.assertEqual(self.guard.start_owner_review(self.identity),
                         dict(local_review_session=True, external_authority=False,
                              dispatch_enabled=False))

    def confirm(self, token):
        return self.guard.confirm_owner_review(token, scope=self.scope, confirmed=True)

    def test_missing_store_and_halt_deny_without_recreating(self):
        self.guard.resume()
        with self.assertRaises(PermissionError):
            self.guard.start_owner_review(self.identity)
        self.assertFalse(self.path.exists())
        self.provision()
        self.guard.set()
        with self.assertRaises(PermissionError):
            self.guard.start_owner_review(self.identity)
        self.guard.resume()
        self.guard.start_owner_review(self.identity)
        self.assertTrue(self.confirm(self.guard.prepare_owner_review(self.scope))['review_matched'])

    def test_exact_local_review_and_replay(self):
        self.start()
        token = self.guard.prepare_owner_review(self.scope)
        self.assertEqual(self.confirm(token), dict(review_matched=True,
                         external_authority=False, dispatch_enabled=False))
        with self.assertRaises(PermissionError):
            self.confirm(token)
        with self.assertRaises(PermissionError):
            self.guard.start_owner_review(self.identity)

    def test_halt_and_ordinary_owner_operation_invalidate_session(self):
        self.start()
        token = self.guard.prepare_owner_review(self.scope)
        self.guard.set()
        self.guard.resume()
        with self.assertRaises(PermissionError):
            self.confirm(token)
        self.login = 'f'*32
        self.guard.start_owner_review(self.identity)
        token = self.guard.prepare_owner_review(self.scope)
        self.guard.sam_accounting_status()
        with self.assertRaises(PermissionError):
            self.confirm(token)

    def test_foreign_thread_cannot_burn_owner_preview(self):
        self.start()
        token = self.guard.prepare_owner_review(self.scope)
        with ThreadPoolExecutor(max_workers=1) as pool:
            with self.assertRaises(PermissionError):
                pool.submit(self.confirm, token).result()
            with self.assertRaises(PermissionError):
                pool.submit(self.guard.logout_owner_review).result()
        self.assertTrue(self.confirm(token)['review_matched'])

    def test_pending_or_revoked_state_denies_confirmation(self):
        self.start()
        token = self.guard.prepare_owner_review(self.scope)
        with patch.object(self.guard, '_advisory_pending', return_value=1):
            with self.assertRaises(PermissionError):
                self.confirm(token)
        self.login = 'f'*32
        self.guard.start_owner_review(self.identity)
        token = self.guard.prepare_owner_review(self.scope)
        self.epoch.change(self.subject, expected=2, enabled=False)
        with self.assertRaises(PermissionError):
            self.confirm(token)

    def test_reentrant_review_and_sam_calls_are_rejected(self):
        self.provision()
        self.guard.resume()
        def identity():
            with self.assertRaises(PermissionError):
                self.guard.logout_owner_review()
            with self.assertRaises(PermissionError):
                self.guard.prepare_sam_registration_consent('1'*32, '2'*64)
            return self.identity()
        self.guard.start_owner_review(identity)
        self.assertTrue(self.confirm(self.guard.prepare_owner_review(self.scope))['review_matched'])

    def test_reentrant_ordinary_owner_operation_invalidates_start(self):
        self.provision()
        self.guard.resume()
        def identity():
            self.guard.sam_accounting_status()
            return self.identity()
        with self.assertRaises(PermissionError):
            self.guard.start_owner_review(identity)
        with self.assertRaises(PermissionError):
            self.guard.prepare_owner_review(self.scope)
        self.guard.start_owner_review(self.identity)
        self.assertTrue(self.confirm(self.guard.prepare_owner_review(self.scope))['review_matched'])

    def test_logout_and_scope_restriction(self):
        self.start()
        token = self.guard.prepare_owner_review(self.scope)
        self.guard.logout_owner_review()
        with self.assertRaises(PermissionError):
            self.confirm(token)
        self.login = 'f'*32
        self.guard.start_owner_review(self.identity)
        with self.assertRaises(PermissionError):
            self.guard.prepare_owner_review(ReviewScope(Action.OUTREACH, 'c'*32, 'd'*64, 'e'*64))

    def test_sam_and_owner_review_previews_invalidate_each_other(self):
        self.start()
        token = self.guard.prepare_owner_review(self.scope)
        sam = self.guard.prepare_sam_registration_consent('1'*32, '2'*64)
        with self.assertRaises(PermissionError):
            self.confirm(token)
        # The failed owner call also burns the SAM preview conservatively.
        with self.assertRaises(PermissionError):
            self.guard.consume_sam_registration_consent(sam, task='1'*32,
                                                        binding='2'*64, confirmed=True)
        sam = self.guard.prepare_sam_registration_consent('1'*32, '2'*64)
        self.login = 'f'*32
        self.guard.start_owner_review(self.identity)
        with self.assertRaises(PermissionError):
            self.guard.consume_sam_registration_consent(sam, task='1'*32,
                                                        binding='2'*64, confirmed=True)

    def test_revocation_at_prepare_return_boundary_denies(self):
        self.start()
        coordinator = self.guard._owner_review
        prepare = coordinator.prepare

        def revoke(scope):
            result = prepare(scope)
            self.epoch.change(self.subject, expected=2, enabled=False)
            return result

        with patch.object(coordinator, 'prepare', side_effect=revoke):
            with self.assertRaises(PermissionError):
                self.guard.prepare_owner_review(self.scope)
        self.assertIsNone(self.guard._owner_review)
        self.assertFalse(self.guard._owner_review_busy)

    def test_identity_drift_at_confirm_return_boundary_denies(self):
        self.start()
        token = self.guard.prepare_owner_review(self.scope)
        coordinator = self.guard._owner_review
        confirm = coordinator.confirm

        def replace_login(*args, **kwargs):
            result = confirm(*args, **kwargs)
            self.login = 'f' * 32
            return result

        with patch.object(coordinator, 'confirm', side_effect=replace_login):
            with self.assertRaises(PermissionError):
                self.confirm(token)
        self.assertIsNone(self.guard._owner_review)
        self.assertFalse(self.guard._owner_review_busy)
        with self.assertRaises(PermissionError):
            self.confirm(token)

    def test_revocation_at_start_return_boundary_denies(self):
        self.provision()
        self.guard.resume()
        start = OwnerReviewCoordinator.start

        def revoke(coordinator):
            result = start(coordinator)
            self.epoch.change(self.subject, expected=2, enabled=False)
            return result

        with patch.object(OwnerReviewCoordinator, 'start', revoke):
            with self.assertRaises(PermissionError):
                self.guard.start_owner_review(self.identity)
        self.assertIsNone(self.guard._owner_review)
        self.assertFalse(self.guard._owner_review_busy)
        with self.assertRaises(PermissionError):
            self.guard.prepare_owner_review(self.scope)

    def test_login_drift_at_start_return_boundary_denies_and_burns_login(self):
        self.provision()
        self.guard.resume()
        start = OwnerReviewCoordinator.start
        original_login = self.login

        def replace_login(coordinator):
            result = start(coordinator)
            self.login = 'f' * 32
            return result

        with patch.object(OwnerReviewCoordinator, 'start', replace_login):
            with self.assertRaises(PermissionError):
                self.guard.start_owner_review(self.identity)
        self.assertIsNone(self.guard._owner_review)
        self.assertFalse(self.guard._owner_review_busy)
        self.assertTrue(self.epoch.login_is_claimed(
            self.subject, expected=2, login=original_login))
        self.login = original_login
        with self.assertRaises(PermissionError):
            self.guard.start_owner_review(self.identity)
        self.login = 'f' * 32
        self.assertFalse(self.guard.start_owner_review(self.identity)['dispatch_enabled'])

    def replace_epoch_store(self):
        replacement = self.root / 'synthetic-epoch-replacement.sqlite3'
        replacement.write_bytes(self.path.read_bytes())
        before = self.path.stat()
        os.replace(replacement, self.path)
        after = self.path.stat()
        self.assertNotEqual((before.st_dev, before.st_ino),
                            (after.st_dev, after.st_ino))

    def test_epoch_replacement_inside_identity_callback_denies(self):
        self.provision()
        self.guard.resume()

        def replace_then_observe():
            self.replace_epoch_store()
            return self.identity()

        with self.assertRaises(PermissionError):
            self.guard.start_owner_review(replace_then_observe)
        self.assertIsNone(self.guard._owner_review)
        self.assertFalse(self.guard._owner_review_busy)
        self.assertFalse(self.epoch.login_is_claimed(
            self.subject, expected=2, login=self.login))

    def test_epoch_replacement_at_start_return_denies(self):
        self.provision()
        self.guard.resume()
        start = OwnerReviewCoordinator.start

        def replace_after_start(coordinator):
            result = start(coordinator)
            self.replace_epoch_store()
            return result

        with patch.object(OwnerReviewCoordinator, 'start', replace_after_start):
            with self.assertRaises(PermissionError):
                self.guard.start_owner_review(self.identity)
        self.assertIsNone(self.guard._owner_review)
        self.assertFalse(self.guard._owner_review_busy)
        self.assertTrue(self.epoch.login_is_claimed(
            self.subject, expected=2, login=self.login))

    def test_epoch_replacement_before_prepare_denies(self):
        self.start()
        self.replace_epoch_store()
        with self.assertRaises(PermissionError):
            self.guard.prepare_owner_review(self.scope)
        self.assertIsNone(self.guard._owner_review)
        self.assertFalse(self.guard._owner_review_busy)

    def test_epoch_replacement_at_confirm_return_denies(self):
        self.start()
        token = self.guard.prepare_owner_review(self.scope)
        coordinator = self.guard._owner_review
        confirm = coordinator.confirm

        def replace_after_confirm(*args, **kwargs):
            result = confirm(*args, **kwargs)
            self.replace_epoch_store()
            return result

        with patch.object(coordinator, 'confirm', side_effect=replace_after_confirm):
            with self.assertRaises(PermissionError):
                self.confirm(token)
        self.assertIsNone(self.guard._owner_review)
        self.assertFalse(self.guard._owner_review_busy)
        with self.assertRaises(PermissionError):
            self.confirm(token)

    def test_atomic_checkpoint_appearing_inside_authentication_denies_without_claim(self):
        self.provision()
        self.guard.resume()
        checkpoint = self.root / 'owner-atomic.plan.dpapi'

        def introduce_checkpoint():
            checkpoint.write_bytes(b'synthetic recovery record')
            return self.identity()

        with self.assertRaises(PermissionError):
            self.guard.start_owner_review(introduce_checkpoint)
        self.assertIsNone(self.guard._owner_review)
        self.assertFalse(self.guard._owner_review_busy)
        self.assertFalse(self.epoch.login_is_claimed(
            self.subject, expected=2, login=self.login))
        self.assertEqual(checkpoint.read_bytes(), b'synthetic recovery record')

    def test_atomic_checkpoint_appearing_at_confirmation_return_invalidates_session(self):
        self.start()
        token = self.guard.prepare_owner_review(self.scope)
        coordinator = self.guard._owner_review
        confirm = coordinator.confirm
        checkpoint = self.root / 'owner-atomic.plan.dpapi'

        def introduce_checkpoint(*args, **kwargs):
            result = confirm(*args, **kwargs)
            checkpoint.write_bytes(b'synthetic recovery record')
            return result

        with patch.object(coordinator, 'confirm', side_effect=introduce_checkpoint):
            with self.assertRaises(PermissionError):
                self.confirm(token)
        self.assertIsNone(self.guard._owner_review)
        self.assertFalse(self.guard._owner_review_busy)
        self.assertEqual(checkpoint.read_bytes(), b'synthetic recovery record')
        with self.assertRaises(PermissionError):
            self.confirm(token)
