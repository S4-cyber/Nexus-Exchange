"""Owned synthetic sessions only; no identity provider or external actions."""
from dataclasses import replace
from threading import Thread
from unittest import TestCase

from nexus_exchange.governor import Action, decide
from nexus_exchange.owner_review_consent import OwnerSession, ReviewScope, OwnerReviewConsent


class OwnerReviewConsentTests(TestCase):
    def setUp(self):
        self.session = OwnerSession('a'*32, 'b'*32, 1, 4)
        self.stamp = 100
        self.scope = ReviewScope(Action.DRAFT, 'c'*32, 'd'*64, 'e'*64)
        self.consent = OwnerReviewConsent(lambda: self.session, clock=lambda: self.stamp)

    def confirm(self, token, scope=None, confirmed=True):
        return self.consent.confirm(token, scope=self.scope if scope is None else scope,
                                    confirmed=confirmed)

    def test_valid_review_is_not_authority_and_is_single_use(self):
        token = self.consent.prepare(self.scope)
        self.assertEqual(self.confirm(token), dict(review_matched=True,
                         external_authority=False, dispatch_enabled=False))
        with self.assertRaises(PermissionError):
            self.confirm(token)
        for action in (Action.OUTREACH, Action.PAYMENT, Action.SIGNATURE, Action.BROKERAGE):
            self.assertFalse(decide(action, halted=False).allowed)

    def test_every_scope_change_burns_preview(self):
        for scope in (replace(self.scope, action=Action.SIMULATE),
                      replace(self.scope, task_id='f'*32),
                      replace(self.scope, recipient_sha256='f'*64),
                      replace(self.scope, payload_sha256='f'*64)):
            with self.subTest(scope=scope):
                token = self.consent.prepare(self.scope)
                with self.assertRaises(PermissionError):
                    self.confirm(token, scope)
                with self.assertRaises(PermissionError):
                    self.confirm(token)

    def test_identity_session_revocation_runtime_and_logout_drift(self):
        original = self.session
        for current in (replace(original, subject_id='f'*32),
                        replace(original, session_id='f'*32),
                        replace(original, auth_revision=2),
                        replace(original, runtime_revision=5), None):
            with self.subTest(current=current):
                self.session = original
                token = self.consent.prepare(self.scope)
                self.session = current
                with self.assertRaises(PermissionError):
                    self.confirm(token)
                self.session = original
                with self.assertRaises(PermissionError):
                    self.confirm(token)

    def test_halt_or_revocation_during_clock_sample_denies(self):
        revoke = False
        def clock():
            if revoke:
                self.session = None
            return self.stamp
        self.consent = OwnerReviewConsent(lambda: self.session, clock=clock)
        token = self.consent.prepare(self.scope)
        revoke = True
        with self.assertRaises(PermissionError):
            self.confirm(token)

    def test_expiry_clock_rollback_and_new_instance(self):
        for delta in (-1, 30_000_000_000):
            self.stamp = 100
            token = self.consent.prepare(self.scope)
            self.stamp += delta
            with self.assertRaises(PermissionError):
                self.confirm(token)
        self.stamp = 100
        token = self.consent.prepare(self.scope)
        fresh = OwnerReviewConsent(lambda: self.session, clock=lambda: self.stamp)
        with self.assertRaises(PermissionError):
            fresh.confirm(token, scope=self.scope, confirmed=True)

    def test_invalid_scope_and_state_fail_closed(self):
        for action in Action:
            if action not in (Action.DRAFT, Action.SIMULATE):
                with self.assertRaises(PermissionError):
                    self.consent.prepare(replace(self.scope, action=action))
        for scope in (replace(self.scope, task_id='x'),
                      replace(self.scope, recipient_sha256='D'*64),
                      replace(self.scope, payload_sha256=b'e'*64),
                      replace(self.scope, action='draft')):
            with self.assertRaises(PermissionError):
                self.consent.prepare(scope)
        for session in (None, True, replace(self.session, auth_revision=True),
                        replace(self.session, runtime_revision=0)):
            self.session = session
            with self.assertRaises(PermissionError):
                self.consent.prepare(self.scope)

    def test_failed_confirmation_and_foreign_thread(self):
        token = self.consent.prepare(self.scope)
        errors = []
        def foreign():
            try:
                self.confirm(token)
            except PermissionError as exc:
                errors.append(exc)
        t = Thread(target=foreign)
        t.start(); t.join(2)
        self.assertFalse(t.is_alive())
        self.assertEqual(len(errors), 1)
        self.assertTrue(self.confirm(token)['review_matched'])
        token = self.consent.prepare(self.scope)
        with self.assertRaises(PermissionError):
            self.confirm(token, confirmed=1)
        with self.assertRaises(PermissionError):
            self.confirm(token)

    def test_reentrant_callback_cannot_replace_preview(self):
        def state():
            with self.assertRaises(PermissionError):
                self.consent.prepare(self.scope)
            return self.session
        self.consent = OwnerReviewConsent(state, clock=lambda: self.stamp)
        token = self.consent.prepare(self.scope)
        self.assertTrue(self.confirm(token)['review_matched'])

    def test_initial_session_read_cannot_extend_prepare_deadline(self):
        calls = 0
        def state():
            nonlocal calls
            calls += 1
            if calls == 1:
                self.stamp += 30_000_000_000
            return self.session
        self.consent = OwnerReviewConsent(state, clock=lambda: self.stamp)
        with self.assertRaises(PermissionError):
            self.consent.prepare(self.scope)
        self.assertEqual(calls, 1)

    def test_initial_session_read_rollback_denied_before_inner_read(self):
        calls = 0
        def state():
            nonlocal calls
            calls += 1
            if calls == 1:
                self.stamp -= 1
            return self.session
        self.consent = OwnerReviewConsent(state, clock=lambda: self.stamp)
        with self.assertRaises(PermissionError):
            self.consent.prepare(self.scope)
        self.assertEqual(calls, 1)

    def test_partial_initial_session_delay_charged_to_confirmation(self):
        calls = 0
        def state():
            nonlocal calls
            calls += 1
            if calls == 1:
                self.stamp += 5
            return self.session
        self.consent = OwnerReviewConsent(state, clock=lambda: self.stamp)
        token = self.consent.prepare(self.scope)
        self.stamp = 100 + 30_000_000_000
        with self.assertRaises(PermissionError):
            self.confirm(token)
        self.assertEqual(calls, 3)
        self.stamp -= 1
        with self.assertRaises(PermissionError):
            self.confirm(token)
