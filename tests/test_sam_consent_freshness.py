"""Preflight freshness never grants authority or extends a consent lifetime."""
from concurrent.futures import ThreadPoolExecutor
from unittest import TestCase

from nexus_exchange.sam_canonical_consent import CanonicalRegistrationConsent
from nexus_exchange.sam_registration_consent import RegistrationConsent


class ConsentFreshnessTests(TestCase):
    def setUp(self):
        self.now = 100
        self.calls = 0
        self.scope_stamp = None
        self.revision = 1
        self.consent = CanonicalRegistrationConsent(
            self.scope, lambda: self.revision, clock=lambda: self.now)

    def scope(self, uei, api_key):
        self.calls += 1
        if self.scope_stamp is not None:
            self.now = self.scope_stamp
        return dict(task='a' * 32, binding='b' * 64,
                    external_authority=False, dispatch_enabled=False)

    def prepare(self):
        return self.consent.prepare('synthetic', 'synthetic')

    def consume(self, token):
        return self.consent.consume(token, uei='synthetic', api_key='synthetic',
                                    confirmed=True)

    def test_expired_preview_denied_without_scope_read(self):
        token = self.prepare()
        self.now += 30_000_000_000
        with self.assertRaisesRegex(PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
            self.consume(token)
        self.assertEqual(self.calls, 1)
        self.now = 100
        with self.assertRaises(PermissionError):
            self.consume(token)
        self.assertEqual(self.calls, 1)

    def test_invalid_clock_denied_without_scope_read(self):
        for stamp in (99, -1, True, None, 100.5):
            with self.subTest(stamp=stamp):
                self.now = 100
                token = self.prepare()
                calls = self.calls
                self.now = stamp
                with self.assertRaises(PermissionError):
                    self.consume(token)
                self.assertEqual(self.calls, calls)

    def test_scope_cannot_extend_original_lifetime(self):
        token = self.prepare()
        self.now += 29_999_999_999
        self.scope_stamp = 30_000_000_100
        with self.assertRaises(PermissionError):
            self.consume(token)
        self.assertEqual(self.calls, 2)

    def test_clock_regression_during_scope_denied(self):
        token = self.prepare()
        self.now = 500
        self.scope_stamp = 400  # still later than creation, earlier than preflight
        with self.assertRaises(PermissionError):
            self.consume(token)
        self.assertEqual(self.calls, 2)

    def test_fresh_preview_still_single_use(self):
        token = self.prepare()
        self.now += 29_999_999_999
        self.assertEqual(self.consume(token), dict(consent_matched=True,
                         external_authority=False, dispatch_enabled=False))
        with self.assertRaises(PermissionError):
            self.consume(token)
        self.assertEqual(self.calls, 2)

    def test_lower_level_preflight_cannot_be_used_by_foreign_thread(self):
        consent = RegistrationConsent(lambda: self.revision, clock=lambda: self.now)
        token = consent.prepare('a' * 32, 'b' * 64)
        with ThreadPoolExecutor(max_workers=1) as pool:
            with self.assertRaises(PermissionError):
                pool.submit(consent.check_freshness).result()
        self.assertIsNone(consent.check_freshness())
        self.assertTrue(consent.consume(token, task='a' * 32, binding='b' * 64,
                                       confirmed=True)['consent_matched'])

    def test_lower_level_expired_preflight_burns_preview(self):
        consent = RegistrationConsent(lambda: self.revision, clock=lambda: self.now)
        token = consent.prepare('a' * 32, 'b' * 64)
        self.now += 30_000_000_000
        with self.assertRaises(PermissionError):
            consent.check_freshness()
        self.now = 100
        with self.assertRaises(PermissionError):
            consent.consume(token, task='a' * 32, binding='b' * 64, confirmed=True)
