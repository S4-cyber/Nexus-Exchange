"""Fault injection at trusted callbacks; no real credentials or transport."""
from unittest import TestCase

from nexus_exchange.sam_canonical_consent import CanonicalRegistrationConsent


class CanonicalConsentReentrancyTests(TestCase):
    def setUp(self):
        self.callback = None
        self.phase = None
        self.uei = 'ZZZZ12345678'
        self.key = 'synthetic-key'
        self.consent = CanonicalRegistrationConsent(self.scope, self.state, clock=self.clock)

    def scope(self, uei, key):
        if self.phase == 'scope':
            self.callback()
        return dict(task='a'*32, binding='b'*64,
                    external_authority=False, dispatch_enabled=False)

    def state(self):
        if self.phase == 'state':
            self.callback()
        return 1

    def clock(self):
        if self.phase == 'clock':
            self.callback()
        return 100

    def prepare(self):
        return self.consent.prepare(self.uei, self.key)

    def consume(self, token):
        return self.consent.consume(token, uei=self.uei, api_key=self.key, confirmed=True)

    def nested_attempt(self, token=None):
        # Disable injection during the nested call to avoid recursion in the
        # predecessor and demonstrate that it actually admits a new preview.
        phase, self.phase = self.phase, None
        try:
            with self.assertRaisesRegex(PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
                self.prepare()
            if token is not None:
                with self.assertRaisesRegex(PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
                    self.consume(token)
        finally:
            self.phase = phase

    def test_prepare_blocks_reentry_at_every_callback(self):
        for phase in ('scope', 'state', 'clock'):
            with self.subTest(phase=phase):
                self.phase = phase
                self.callback = self.nested_attempt
                token = self.prepare()
                self.phase = None
                self.assertTrue(self.consume(token)['consent_matched'])

    def test_consume_blocks_reentry_at_every_callback(self):
        for phase in ('scope', 'state', 'clock'):
            with self.subTest(phase=phase):
                self.phase = None
                token = self.prepare()
                self.callback = lambda: self.nested_attempt(token)
                self.phase = phase
                self.assertEqual(self.consume(token), dict(consent_matched=True,
                    external_authority=False, dispatch_enabled=False))
                self.phase = None
                with self.assertRaises(PermissionError):
                    self.consume(token)

    def test_uncaught_reentry_burns_preview_and_releases_guard(self):
        token = self.prepare()
        def reenter():
            self.phase = None
            self.prepare()
        self.callback = reenter
        self.phase = 'state'
        with self.assertRaisesRegex(PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
            self.consume(token)
        self.phase = None
        with self.assertRaises(PermissionError):
            self.consume(token)
        self.assertTrue(self.consume(self.prepare())['consent_matched'])
