"""Exercise the real RuntimeGuard with private synthetic authentication stores."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from unittest.mock import patch

from nexus_exchange.governor import Action
from nexus_exchange.owner_authorization_epoch import OwnerAuthorizationEpoch
from nexus_exchange.owner_passphrase import OwnerPassphraseStore
from nexus_exchange.owner_review_consent import ReviewScope
from nexus_exchange.owner_runtime_review import OWNER_AUTHORIZATION_DB, OWNER_PASSPHRASE_DB
from nexus_exchange.runtime_guard import RuntimeGuard


class ActualOwnerRuntimeTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.subject = 'a' * 32
        self.phrase = 'synthetic passphrase for runtime integration'
        self.epoch = OwnerAuthorizationEpoch(self.root / OWNER_AUTHORIZATION_DB)
        self.epoch.initialize(self.subject)
        self.epoch.change(self.subject, expected=1, enabled=True)
        OwnerPassphraseStore(self.root / OWNER_PASSPHRASE_DB).initialize(
            self.subject, self.phrase)
        self.scope = ReviewScope(Action.DRAFT, 'b'*32, 'c'*64, 'd'*64)

    def start(self, guard):
        return guard._start_owner_review_with_passphrase(self.subject, self.phrase)

    def assert_fault_clears(self, guard):
        self.assertTrue(guard.is_set())
        self.assertTrue(guard._faulted)
        self.assertIsNone(guard._owner_review)
        self.assertIsNone(guard._sam_consent)
        self.assertIsNone(guard._advisory_preview)

    def test_real_login_review_halt_and_restart(self):
        with RuntimeGuard(self.root) as guard:
            with self.assertRaises(PermissionError):
                self.start(guard)
            guard.resume()
            self.assertEqual(self.start(guard), dict(local_review_session=True,
                             external_authority=False, dispatch_enabled=False))
            token = guard.prepare_owner_review(self.scope)
            self.assertEqual(guard.confirm_owner_review(token, scope=self.scope, confirmed=True),
                             dict(review_matched=True, external_authority=False,
                                  dispatch_enabled=False))
            token = guard.prepare_owner_review(self.scope)
            guard.set()
            self.assertIsNone(guard._owner_review)
            with self.assertRaises(PermissionError):
                guard.confirm_owner_review(token, scope=self.scope, confirmed=True)
        with RuntimeGuard(self.root) as guard:
            self.assertTrue(guard.is_set())
            guard.resume()
            self.start(guard)
            fresh = guard.prepare_owner_review(self.scope)
            with self.assertRaises(PermissionError):
                guard.confirm_owner_review(token, scope=self.scope, confirmed=True)
            with self.assertRaises(PermissionError):
                guard.confirm_owner_review(fresh, scope=self.scope, confirmed=True)

    def test_real_runtime_read_failure_clears_authenticated_review(self):
        with RuntimeGuard(self.root) as guard:
            guard.resume()
            self.start(guard)
            token = guard.prepare_owner_review(self.scope)
            guard._advisory_preview = object()
            with patch.object(guard, '_read', side_effect=OSError('synthetic persistence fault')):
                with self.assertRaises(OSError):
                    guard.status()
            self.assert_fault_clears(guard)
            with self.assertRaises(PermissionError):
                guard.confirm_owner_review(token, scope=self.scope, confirmed=True)
            with self.assertRaises(PermissionError):
                guard.resume()

    def test_real_marker_failure_clears_authenticated_review(self):
        with RuntimeGuard(self.root) as guard:
            guard.resume()
            self.start(guard)
            token = guard.prepare_owner_review(self.scope)
            guard._advisory_preview = object()
            db = guard.events.db
            db.execute('CREATE TRIGGER bad_marker AFTER INSERT ON advisory_launch_v1 '
                       'BEGIN SELECT 1; END')
            try:
                with self.assertRaisesRegex(ValueError, 'trigger'):
                    guard.status()
                self.assert_fault_clears(guard)
            finally:
                db.execute('DROP TRIGGER bad_marker')
            with self.assertRaises(PermissionError):
                guard.confirm_owner_review(token, scope=self.scope, confirmed=True)

    def test_real_revocation_denies_review(self):
        with RuntimeGuard(self.root) as guard:
            guard.resume()
            self.start(guard)
            token = guard.prepare_owner_review(self.scope)
            self.epoch.change(self.subject, expected=2, enabled=False)
            with self.assertRaises(PermissionError):
                guard.confirm_owner_review(token, scope=self.scope, confirmed=True)
            self.assertIsNone(guard._owner_review)
            with self.assertRaises(PermissionError):
                self.start(guard)

    def foreign_halt(self, guard):
        results = []
        def signal():
            try:
                guard.set()
            except PermissionError:
                results.append('owner-only persistence')
        thread = Thread(target=signal)
        thread.start()
        thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(results, ['owner-only persistence'])
        self.assertTrue(guard.is_set())

    def test_emergency_signal_during_resume_commit_is_not_cleared(self):
        with RuntimeGuard(self.root) as guard:
            persist = guard._persist
            def interrupt(state, reason):
                persist(state, reason)
                if state == 'offline_ready':
                    self.foreign_halt(guard)
            with patch.object(guard, '_persist', side_effect=interrupt):
                with self.assertRaisesRegex(PermissionError, 'emergency halt interrupted resume'):
                    guard.resume()
            self.assertTrue(guard.is_set())
            status = guard.status()
            self.assertEqual(status['persisted_state'], 'halted')
            self.assertEqual(status['reason'], 'emergency')
            self.assertFalse(status['external_authority'])
            with self.assertRaises(PermissionError):
                self.start(guard)
            guard.resume()
            self.assertFalse(guard.is_set())
            self.assertFalse(self.start(guard)['dispatch_enabled'])

    def test_emergency_signal_during_idempotent_resume_is_not_success(self):
        with RuntimeGuard(self.root) as guard:
            guard.resume()
            self.start(guard)
            token = guard.prepare_owner_review(self.scope)
            check = guard._require_sam_resume_clear
            def interrupt():
                check()
                self.foreign_halt(guard)
            with patch.object(guard, '_require_sam_resume_clear', side_effect=interrupt):
                with self.assertRaisesRegex(PermissionError, 'emergency halt interrupted resume'):
                    guard.resume()
            self.assertTrue(guard.is_set())
            self.assertEqual(guard.status()['persisted_state'], 'halted')
            self.assertEqual(guard.status()['reason'], 'emergency')
            self.assertIsNone(guard._owner_review)
            with self.assertRaises(PermissionError):
                guard.confirm_owner_review(token, scope=self.scope, confirmed=True)

    def test_foreign_halt_after_coordinator_start_denies_session(self):
        from nexus_exchange.owner_review_coordinator import OwnerReviewCoordinator
        with RuntimeGuard(self.root) as guard:
            guard.resume()
            start = OwnerReviewCoordinator.start

            def interrupt(coordinator):
                result = start(coordinator)
                self.foreign_halt(guard)
                return result

            with patch.object(OwnerReviewCoordinator, 'start', interrupt):
                with self.assertRaises(PermissionError):
                    self.start(guard)
            self.assertTrue(guard.is_set())
            self.assertIsNone(guard._owner_review)

    def test_foreign_halt_after_coordinator_prepare_denies_token(self):
        with RuntimeGuard(self.root) as guard:
            guard.resume()
            self.start(guard)
            coordinator = guard._owner_review
            prepare = coordinator.prepare

            def interrupt(scope):
                result = prepare(scope)
                self.foreign_halt(guard)
                return result

            with patch.object(coordinator, 'prepare', side_effect=interrupt):
                with self.assertRaises(PermissionError):
                    guard.prepare_owner_review(self.scope)
            self.assertTrue(guard.is_set())
            self.assertIsNone(guard._owner_review)

    def test_foreign_halt_after_coordinator_confirm_denies_match(self):
        with RuntimeGuard(self.root) as guard:
            guard.resume()
            self.start(guard)
            token = guard.prepare_owner_review(self.scope)
            coordinator = guard._owner_review
            confirm = coordinator.confirm

            def interrupt(*args, **kwargs):
                result = confirm(*args, **kwargs)
                self.foreign_halt(guard)
                return result

            with patch.object(coordinator, 'confirm', side_effect=interrupt):
                with self.assertRaises(PermissionError):
                    guard.confirm_owner_review(token, scope=self.scope, confirmed=True)
            self.assertTrue(guard.is_set())
            self.assertIsNone(guard._owner_review)
            with self.assertRaises(PermissionError):
                guard.confirm_owner_review(token, scope=self.scope, confirmed=True)
