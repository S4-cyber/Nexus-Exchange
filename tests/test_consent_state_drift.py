"""Synthetic state drift during offline consent sampling; no transport."""
from unittest import TestCase

from nexus_exchange.sam_registration_consent import RegistrationConsent
from nexus_exchange.sam_canonical_consent import CanonicalRegistrationConsent


class ConsentStateDriftTests(TestCase):
    def setUp(self):
        self.revision = 1
        self.after_clock = None
        self.task = 'a' * 32
        self.binding = 'b' * 64
        self.consent = RegistrationConsent(self.state, clock=self.clock)

    def state(self):
        return self.revision

    def clock(self):
        if self.after_clock is not None:
            self.revision = self.after_clock
        return 100

    def prepare(self):
        return self.consent.prepare(self.task, self.binding)

    def consume(self, token):
        return self.consent.consume(token, task=self.task, binding=self.binding, confirmed=True)

    def test_prepare_rejects_revision_change_and_releases_guard(self):
        old = self.prepare()
        self.after_clock = 2
        with self.assertRaisesRegex(PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
            self.prepare()
        self.after_clock = None
        with self.assertRaises(PermissionError):
            self.consume(old)
        self.assertTrue(self.consume(self.prepare())['consent_matched'])

    def test_consume_rejects_revision_change_and_burns_preview(self):
        token = self.prepare()
        self.after_clock = 2
        with self.assertRaisesRegex(PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
            self.consume(token)
        self.after_clock = None
        with self.assertRaises(PermissionError):
            self.consume(token)
        self.assertTrue(self.consume(self.prepare())['consent_matched'])

    def test_second_state_must_be_exact_integer(self):
        for invalid in (True, 1.0, 0, -1, 1_000_000_001):
            with self.subTest(invalid=invalid):
                self.revision = 1
                self.after_clock = invalid
                with self.assertRaises(PermissionError):
                    self.prepare()

    def test_canonical_confirmation_inherits_state_drift_denial(self):
        consent = CanonicalRegistrationConsent(
            lambda uei, key: dict(task=self.task, binding=self.binding,
                                  external_authority=False, dispatch_enabled=False),
            self.state, clock=self.clock)
        token = consent.prepare('ZZZZ12345678', 'synthetic-key')
        self.after_clock = 2
        with self.assertRaises(PermissionError):
            consent.consume(token, uei='ZZZZ12345678', api_key='synthetic-key', confirmed=True)
        self.after_clock = None
        with self.assertRaises(PermissionError):
            consent.consume(token, uei='ZZZZ12345678', api_key='synthetic-key', confirmed=True)
        token = consent.prepare('ZZZZ12345678', 'synthetic-key')
        self.assertEqual(consent.consume(token, uei='ZZZZ12345678', api_key='synthetic-key', confirmed=True),
                         dict(consent_matched=True, external_authority=False, dispatch_enabled=False))
