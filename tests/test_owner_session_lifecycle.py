"""Synthetic provider and runtime state; no actual authentication or dispatch."""
from dataclasses import replace
from threading import Thread
from unittest import TestCase
from unittest.mock import patch

from nexus_exchange.governor import Action
from nexus_exchange.owner_review_consent import OwnerReviewConsent, ReviewScope
from nexus_exchange.owner_session_lifecycle import OwnerAdmission, OwnerSessionLifecycle


class OwnerSessionLifecycleTests(TestCase):
    def setUp(self):
        self.state = OwnerAdmission('a'*32, 1, 4)
        self.stamp = 100
        self.lifecycle = OwnerSessionLifecycle(lambda: self.state, clock=lambda: self.stamp)
        self.scope = ReviewScope(Action.DRAFT, 'c'*32, 'd'*64, 'e'*64)

    def test_single_issue_and_no_sliding_expiry(self):
        self.assertIsNone(self.lifecycle.current())
        session = self.lifecycle.start()
        self.assertEqual(session, self.lifecycle.current())
        self.stamp += 299_999_999_999
        self.assertEqual(session, self.lifecycle.current())
        self.stamp += 1
        self.assertIsNone(self.lifecycle.current())
        with self.assertRaises(PermissionError):
            self.lifecycle.start()

    def test_logout_burns_pending_review_and_cannot_restart(self):
        self.lifecycle.start()
        consent = OwnerReviewConsent(self.lifecycle.current, clock=lambda: self.stamp)
        token = consent.prepare(self.scope)
        self.lifecycle.logout()
        self.assertIsNone(self.lifecycle.current())
        with self.assertRaises(PermissionError):
            consent.confirm(token, scope=self.scope, confirmed=True)
        with self.assertRaises(PermissionError):
            self.lifecycle.start()
        self.lifecycle.logout()

    def test_role_or_runtime_drift_never_revives(self):
        original = self.state
        for changed in (None, replace(original, subject_id='b'*32),
                        replace(original, auth_revision=2), replace(original, runtime_revision=5)):
            with self.subTest(changed=changed):
                self.state = original
                lifecycle = OwnerSessionLifecycle(lambda: self.state, clock=lambda: self.stamp)
                lifecycle.start()
                self.state = changed
                self.assertIsNone(lifecycle.current())
                self.state = original
                self.assertIsNone(lifecycle.current())

    def test_invalid_state_cannot_issue_and_failure_is_terminal(self):
        original = self.state
        for bad in (None, True, ('a'*32, 1, 4), replace(original, subject_id='A'*32),
                    replace(original, auth_revision=True), replace(original, runtime_revision=0)):
            with self.subTest(bad=bad):
                self.state = bad
                lifecycle = OwnerSessionLifecycle(lambda: self.state, clock=lambda: self.stamp)
                with self.assertRaises(PermissionError):
                    lifecycle.start()
                self.state = original
                with self.assertRaises(PermissionError):
                    lifecycle.start()

    def test_clock_rollback_after_read_invalidates(self):
        self.lifecycle.start()
        self.stamp += 20
        self.assertIsNotNone(self.lifecycle.current())
        self.stamp -= 1
        self.assertIsNone(self.lifecycle.current())
        self.stamp += 100
        self.assertIsNone(self.lifecycle.current())

    def test_state_changes_during_clock_or_entropy_are_denied(self):
        original = self.state
        def clock():
            self.state = None
            return self.stamp
        lifecycle = OwnerSessionLifecycle(lambda: self.state, clock=clock)
        with self.assertRaises(PermissionError):
            lifecycle.start()
        self.state = original
        def entropy(_):
            self.state = None
            return 'b'*32
        with patch('nexus_exchange.owner_session_lifecycle.token_hex', entropy):
            with self.assertRaises(PermissionError):
                self.lifecycle.start()
        self.assertIsNone(self.lifecycle.current())

    def test_provider_exception_is_redacted_and_revokes(self):
        def source():
            if self.state is None:
                raise RuntimeError('synthetic sensitive provider error')
            return self.state
        lifecycle = OwnerSessionLifecycle(source, clock=lambda: self.stamp)
        lifecycle.start()
        original = self.state
        self.state = None
        self.assertIsNone(lifecycle.current())
        self.state = original
        self.assertIsNone(lifecycle.current())

    def test_foreign_thread_and_reentrant_calls_cannot_mutate(self):
        observed = []
        def source():
            with self.assertRaises(PermissionError):
                lifecycle.logout()
            return self.state
        lifecycle = OwnerSessionLifecycle(source, clock=lambda: self.stamp)
        session = lifecycle.start()
        def foreign():
            for action in (lifecycle.start, lifecycle.current, lifecycle.logout):
                try:
                    action()
                except PermissionError:
                    observed.append(True)
        thread = Thread(target=foreign)
        thread.start(); thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(observed, [True]*3)
        self.assertEqual(lifecycle.current(), session)

    def test_new_instance_cannot_confirm_old_consent(self):
        session = self.lifecycle.start()
        current = self.lifecycle
        consent = OwnerReviewConsent(lambda: current.current(), clock=lambda: self.stamp)
        token = consent.prepare(self.scope)
        current.logout()
        current = OwnerSessionLifecycle(lambda: self.state, clock=lambda: self.stamp)
        self.assertNotEqual(current.start().session_id, session.session_id)
        with self.assertRaises(PermissionError):
            consent.confirm(token, scope=self.scope, confirmed=True)
        fresh = consent.prepare(self.scope)
        self.assertEqual(consent.confirm(fresh, scope=self.scope, confirmed=True),
                         dict(review_matched=True, external_authority=False, dispatch_enabled=False))
