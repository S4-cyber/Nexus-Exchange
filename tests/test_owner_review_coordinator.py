from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from nexus_exchange.governor import Action
from nexus_exchange.owner_authorization_epoch import OwnerAuthorizationEpoch
from nexus_exchange.owner_review_consent import ReviewScope
from nexus_exchange.owner_review_coordinator import AuthenticatedOwner, OwnerReviewCoordinator


class OwnerReviewCoordinatorTests(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'owner.sqlite3'
        self.epoch = OwnerAuthorizationEpoch(self.path)
        self.subject = 'a' * 32
        self.epoch.initialize(self.subject)
        self.epoch.change(self.subject, expected=1, enabled=True)
        self.identity = AuthenticatedOwner(self.subject, 'b' * 32, 2)
        self.runtime = 7
        self.stamp = 0
        self.scope = ReviewScope(Action.DRAFT, 'c' * 32, 'd' * 64, 'e' * 64)

    def coordinator(self, identity=None, runtime=None):
        return OwnerReviewCoordinator(self.epoch, identity or (lambda: self.identity),
                                      runtime or (lambda: self.runtime), clock=lambda: self.stamp)

    def test_local_review_only_and_single_use(self):
        c = self.coordinator()
        c.start()
        token = c.prepare(self.scope)
        self.assertEqual(c.confirm(token, scope=self.scope, confirmed=True),
                         {'review_matched': True, 'external_authority': False, 'dispatch_enabled': False})
        with self.assertRaises(PermissionError):
            c.confirm(token, scope=self.scope, confirmed=True)

    def test_revocation_and_reenable_cannot_reuse_login(self):
        c = self.coordinator()
        c.start()
        token = c.prepare(self.scope)
        other = OwnerAuthorizationEpoch(self.path)
        other.change(self.subject, expected=2, enabled=False)
        other.change(self.subject, expected=3, enabled=True)
        with self.assertRaises(PermissionError):
            c.confirm(token, scope=self.scope, confirmed=True)
        with self.assertRaises(PermissionError):
            self.coordinator().start()
        self.identity = AuthenticatedOwner(self.subject, 'f' * 32, 4)
        self.coordinator().start()

    def test_login_replacement_invalidates_even_same_subject(self):
        c = self.coordinator()
        c.start()
        token = c.prepare(self.scope)
        self.identity = AuthenticatedOwner(self.subject, 'f' * 32, 2)
        with self.assertRaises(PermissionError):
            c.confirm(token, scope=self.scope, confirmed=True)
        self.identity = AuthenticatedOwner(self.subject, 'b' * 32, 2)
        with self.assertRaises(PermissionError):
            c.prepare(self.scope)

    def test_runtime_drift_and_halt_are_terminal(self):
        for i, changed in enumerate((None, 8, True), 1):
            with self.subTest(changed=changed):
                self.runtime = 7
                self.identity = AuthenticatedOwner(self.subject, f'{i:032x}', 2)
                c = self.coordinator()
                c.start()
                token = c.prepare(self.scope)
                self.runtime = changed
                with self.assertRaises(PermissionError):
                    c.confirm(token, scope=self.scope, confirmed=True)
                self.runtime = 7
                with self.assertRaises(PermissionError):
                    c.prepare(self.scope)

    def test_revocation_during_runtime_sample_denies(self):
        def runtime():
            self.epoch.change(self.subject, expected=2, enabled=False)
            return 7
        with self.assertRaises(PermissionError):
            self.coordinator(runtime=runtime).start()

    def test_invalid_provider_observations_deny(self):
        for bad in (None, True, AuthenticatedOwner('f'*32, 'b'*32, 2),
                    AuthenticatedOwner(self.subject, 'bad', 2),
                    AuthenticatedOwner(self.subject, 'b'*32, True)):
            self.identity = bad
            with self.subTest(bad=bad), self.assertRaises(PermissionError):
                self.coordinator().start()

    def test_logout_and_expiration(self):
        c = self.coordinator()
        c.start()
        token = c.prepare(self.scope)
        c.logout()
        with self.assertRaises(PermissionError):
            c.confirm(token, scope=self.scope, confirmed=True)
        self.identity = AuthenticatedOwner(self.subject, 'f' * 32, 2)
        c = self.coordinator()
        c.start()
        token = c.prepare(self.scope)
        self.stamp = 30_000_000_000
        with self.assertRaises(PermissionError):
            c.confirm(token, scope=self.scope, confirmed=True)

    def test_no_external_action_can_be_prepared(self):
        c = self.coordinator()
        c.start()
        for action in Action:
            if action not in (Action.DRAFT, Action.SIMULATE):
                with self.subTest(action=action), self.assertRaises(PermissionError):
                    c.prepare(ReviewScope(action, 'c'*32, 'd'*64, 'e'*64))
