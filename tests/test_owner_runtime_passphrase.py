"""Passphrase-to-review integration with synthetic runtime, real auth stores."""
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import current_thread
from unittest import TestCase
from unittest.mock import patch

from nexus_exchange import owner_passphrase, owner_runtime_review
from nexus_exchange.governor import Action
from nexus_exchange.owner_authorization_epoch import OwnerAuthorizationEpoch
from nexus_exchange.owner_passphrase import OwnerPassphraseStore
from nexus_exchange.owner_review_consent import ReviewScope
from nexus_exchange.owner_review_coordinator import OwnerReviewCoordinator
from nexus_exchange.owner_runtime_review import OwnerRuntimeReview, OWNER_AUTHORIZATION_DB


class RuntimeFixture(OwnerRuntimeReview):
    """Substitute only RuntimeGuard I/O, not review or authentication logic."""
    def __init__(self, root):
        self._directory = root
        self.thread = current_thread()
        self.revision = 1
        self.halted = False
        self._faulted = False
        self._owner_review = self._sam_consent = None
        self._owner_review_busy = self._sam_consent_busy = False

    def _require_owner(self, *, preserve_sam_consent=False, preserve_owner_review=False):
        if current_thread() is not self.thread:
            raise PermissionError('foreign thread')
        if not preserve_sam_consent:
            self._sam_consent = None
        if not preserve_owner_review:
            self._owner_review = None

    def is_set(self):
        return self.halted

    def _sam_consent_revision(self, *, preserve_owner_review=False):
        self._require_owner(preserve_owner_review=preserve_owner_review)
        if self._faulted or self.is_set():
            raise PermissionError('halted')
        return self.revision


class OwnerRuntimePassphraseTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.runtime = RuntimeFixture(self.root)
        self.subject = 'a' * 32
        self.phrase = 'synthetic owner passphrase fixture'
        self.epoch = OwnerAuthorizationEpoch(self.root / OWNER_AUTHORIZATION_DB)
        self.store = OwnerPassphraseStore(self.root / 'owner-passphrase.sqlite3')
        self.scope = ReviewScope(Action.DRAFT, 'c'*32, 'd'*64, 'e'*64)

    def provision(self):
        self.store.initialize(self.subject, self.phrase)
        self.epoch.initialize(self.subject)
        self.epoch.change(self.subject, expected=1, enabled=True)

    def start(self, phrase=None):
        return self.runtime._start_owner_review_with_passphrase(
            self.subject, self.phrase if phrase is None else phrase)

    def test_fresh_login_and_exact_review_no_authority(self):
        self.provision()
        self.assertEqual(self.start(), dict(local_review_session=True,
                         external_authority=False, dispatch_enabled=False))
        first = self.runtime._owner_review._identity()
        self.assertTrue(self.epoch.login_is_claimed(self.subject, expected=2, login=first.login_id))
        token = self.runtime.prepare_owner_review(self.scope)
        self.assertEqual(self.runtime.confirm_owner_review(token, scope=self.scope, confirmed=True),
                         dict(review_matched=True, external_authority=False, dispatch_enabled=False))
        self.runtime.logout_owner_review()
        self.start()
        second = self.runtime._owner_review._identity()
        self.assertNotEqual(first.login_id, second.login_id)
        self.assertEqual(second.auth_revision, 2)
        self.assertTrue(self.epoch.login_is_claimed(self.subject, expected=2, login=second.login_id))

    def test_missing_and_halted_deny_without_provisioning(self):
        with self.assertRaises(PermissionError):
            self.start()
        self.assertEqual(list(self.root.iterdir()), [])
        self.provision()
        self.runtime.halted = True
        with patch.object(owner_passphrase, '_derive') as derive:
            with self.assertRaises(PermissionError):
                self.start()
            derive.assert_not_called()
        self.assertIsNone(self.runtime._owner_review)

    def test_wrong_phrase_invalidates_previous_preview(self):
        self.provision()
        self.start()
        token = self.runtime.prepare_owner_review(self.scope)
        with self.assertRaises(PermissionError):
            self.start('incorrect synthetic passphrase')
        with self.assertRaises(PermissionError):
            self.runtime.confirm_owner_review(token, scope=self.scope, confirmed=True)
        self.assertIsNone(self.runtime._owner_review)

    def test_runtime_revision_drift_during_kdf_denies(self):
        self.provision()
        original = owner_passphrase._derive
        def derive(secret, salt):
            result = original(secret, salt)
            self.runtime.revision += 1
            return result
        with patch.object(owner_passphrase, '_derive', side_effect=derive):
            with self.assertRaises(PermissionError):
                self.start()
        self.assertIsNone(self.runtime._owner_review)
        self.start()

    def test_revocation_after_verification_before_admission_denies(self):
        self.provision()
        def issue(_):
            revoked = self.epoch.change(self.subject, expected=2, enabled=False)
            self.epoch.change(self.subject, expected=revoked, enabled=True)
            return 'b'*32
        with patch.object(owner_runtime_review, 'token_hex', side_effect=issue):
            with self.assertRaises(PermissionError):
                self.start()
        self.assertIsNone(self.runtime._owner_review)

    def test_reentrant_invalidation_during_verification_denies(self):
        self.provision()
        original = owner_passphrase._derive
        def derive(secret, salt):
            self.runtime._require_owner()
            return original(secret, salt)
        with patch.object(owner_passphrase, '_derive', side_effect=derive):
            with self.assertRaises(PermissionError):
                self.start()
        self.assertIsNone(self.runtime._owner_review)

    def test_foreign_thread_cannot_replace_existing_session(self):
        self.provision()
        self.start()
        token = self.runtime.prepare_owner_review(self.scope)
        with ThreadPoolExecutor(max_workers=1) as pool:
            with self.assertRaises(PermissionError):
                pool.submit(self.start).result()
        self.assertTrue(self.runtime.confirm_owner_review(token, scope=self.scope, confirmed=True)['review_matched'])

    def replace_store(self, name):
        target = self.root / name
        replacement = self.root / 'synthetic-replacement.sqlite3'
        replacement.write_bytes(target.read_bytes())
        before = target.stat()
        os.replace(replacement, target)
        after = target.stat()
        self.assertNotEqual((before.st_dev, before.st_ino),
                            (after.st_dev, after.st_ino))

    def test_store_identity_drift_after_verification_denies(self):
        self.provision()
        verify = OwnerPassphraseStore.verify_for_epoch
        for name in (OWNER_AUTHORIZATION_DB, 'owner-passphrase.sqlite3'):
            with self.subTest(name=name):
                def replace_after_verify(store, *args):
                    result = verify(store, *args)
                    self.replace_store(name)
                    return result
                with patch.object(OwnerPassphraseStore, 'verify_for_epoch',
                                  replace_after_verify):
                    with self.assertRaises(PermissionError):
                        self.start()
                self.assertIsNone(self.runtime._owner_review)
                self.assertFalse(self.runtime._owner_review_busy)
        self.assertFalse(self.start()['external_authority'])

    def test_store_identity_drift_after_preview_denies(self):
        self.provision()
        for name in (OWNER_AUTHORIZATION_DB, 'owner-passphrase.sqlite3'):
            with self.subTest(name=name):
                self.start()
                token = self.runtime.prepare_owner_review(self.scope)
                self.replace_store(name)
                with self.assertRaises(PermissionError):
                    self.runtime.confirm_owner_review(token, scope=self.scope,
                                                      confirmed=True)
                self.assertIsNone(self.runtime._owner_review)
                self.assertFalse(self.runtime._owner_review_busy)
        self.assertFalse(self.start()['dispatch_enabled'])

    def test_return_boundary_rejects_fault_or_halt_in_fixture(self):
        self.provision()
        for field in ('halted', '_faulted'):
            with self.subTest(field=field):
                self.start()
                coordinator = self.runtime._owner_review
                prepare = coordinator.prepare

                def interrupt(scope):
                    result = prepare(scope)
                    setattr(self.runtime, field, True)
                    return result

                try:
                    with patch.object(coordinator, 'prepare', side_effect=interrupt):
                        with self.assertRaises(PermissionError):
                            self.runtime.prepare_owner_review(self.scope)
                    self.assertIsNone(self.runtime._owner_review)
                    self.assertFalse(self.runtime._owner_review_busy)
                finally:
                    setattr(self.runtime, field, False)

    def test_storage_drift_at_confirm_return_boundary_denies(self):
        self.provision()
        for name in (OWNER_AUTHORIZATION_DB, 'owner-passphrase.sqlite3'):
            with self.subTest(name=name):
                self.start()
                token = self.runtime.prepare_owner_review(self.scope)
                coordinator = self.runtime._owner_review
                confirm = coordinator.confirm

                def replace_after_match(*args, **kwargs):
                    result = confirm(*args, **kwargs)
                    self.replace_store(name)
                    return result

                with patch.object(coordinator, 'confirm', side_effect=replace_after_match):
                    with self.assertRaises(PermissionError):
                        self.runtime.confirm_owner_review(token, scope=self.scope,
                                                          confirmed=True)
                self.assertIsNone(self.runtime._owner_review)
                self.assertFalse(self.runtime._owner_review_busy)
        self.assertFalse(self.start()['dispatch_enabled'])

    def test_revocation_at_passphrase_start_return_boundary_denies(self):
        self.provision()
        start = OwnerReviewCoordinator.start

        def revoke(coordinator):
            result = start(coordinator)
            self.epoch.change(self.subject, expected=2, enabled=False)
            return result

        with patch.object(OwnerReviewCoordinator, 'start', revoke):
            with self.assertRaises(PermissionError):
                self.start()
        self.assertIsNone(self.runtime._owner_review)
        self.assertFalse(self.runtime._owner_review_busy)
        with self.assertRaises(PermissionError):
            self.runtime.prepare_owner_review(self.scope)

    def test_store_identity_drift_at_start_return_boundary_denies(self):
        self.provision()
        start = OwnerReviewCoordinator.start
        for name in (OWNER_AUTHORIZATION_DB, 'owner-passphrase.sqlite3'):
            with self.subTest(name=name):
                def replace_after_start(coordinator):
                    result = start(coordinator)
                    self.replace_store(name)
                    return result

                with patch.object(OwnerReviewCoordinator, 'start', replace_after_start):
                    with self.assertRaises(PermissionError):
                        self.start()
                self.assertIsNone(self.runtime._owner_review)
                self.assertFalse(self.runtime._owner_review_busy)
        self.assertFalse(self.start()['external_authority'])

    def test_atomic_artifacts_deny_legacy_login_before_passphrase_derivation(self):
        self.provision()
        for name in ('owner-atomic.sqlite3', 'owner-atomic.sqlite3-journal',
                     'owner-atomic.sqlite3-wal', 'owner-atomic.sqlite3-shm',
                     'owner-atomic.plan.dpapi'):
            with self.subTest(name=name):
                artifact = self.root / name
                artifact.write_bytes(b'synthetic atomic layout marker')
                with patch.object(owner_passphrase, '_derive') as derive:
                    with self.assertRaises(PermissionError):
                        self.start()
                    derive.assert_not_called()
                self.assertIsNone(self.runtime._owner_review)
                self.assertFalse(self.runtime._owner_review_busy)
                self.assertEqual(artifact.read_bytes(), b'synthetic atomic layout marker')
                artifact.unlink()
        self.assertFalse(self.start()['dispatch_enabled'])

    def test_ambiguous_atomic_marker_blocks_preview_and_preserves_artifact(self):
        self.provision()
        self.start()
        token = self.runtime.prepare_owner_review(self.scope)
        marker = self.root / 'owner-atomic.plan.dpapi'
        marker.mkdir()
        with self.assertRaises(PermissionError):
            self.runtime.confirm_owner_review(token, scope=self.scope, confirmed=True)
        self.assertTrue(marker.is_dir())
        self.assertIsNone(self.runtime._owner_review)
        self.assertFalse(self.runtime._owner_review_busy)
        self.runtime.logout_owner_review()
