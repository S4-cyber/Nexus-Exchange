from concurrent.futures import ThreadPoolExecutor
from unittest import TestCase

from nexus_exchange.sam_canonical_consent import CanonicalRegistrationConsent

UEI = 'ZZZZ12345678'
KEY = 'synthetic-key-123'
TASK = 'a' * 32
BINDING = 'b' * 64


class CanonicalConsentTests(TestCase):
    def setUp(self):
        self.calls = 0
        self.revision = 1
        self.now = 0
        self.blocked = False
        self.consent = CanonicalRegistrationConsent(self.scope, lambda: self.revision,
                                                    clock=lambda: self.now)

    def scope(self, uei, key):
        self.calls += 1
        if self.blocked:
            raise PermissionError('synthetic-private-detail')
        return {'task': TASK if uei == UEI else 'c' * 32,
                'binding': BINDING if key == KEY else 'd' * 64,
                'external_authority': False, 'dispatch_enabled': False}

    def consume(self, token, uei=UEI, key=KEY, confirmed=True):
        return self.consent.consume(token, uei=uei, api_key=key, confirmed=confirmed)

    def test_rederive_and_one_use(self):
        token = self.consent.prepare(UEI, KEY)
        self.assertEqual(self.consume(token), dict(consent_matched=True, external_authority=False,
                                                   dispatch_enabled=False))
        self.assertEqual(self.calls, 2)
        with self.assertRaises(PermissionError):
            self.consume(token)
        self.assertEqual(self.calls, 2)

    def test_changed_entity_or_key_burns(self):
        for uei, key in (('AAAA12345678', KEY), (UEI, KEY + '-new')):
            token = self.consent.prepare(UEI, KEY)
            with self.assertRaises(PermissionError):
                self.consume(token, uei, key)
            with self.assertRaises(PermissionError):
                self.consume(token)

    def test_history_failure_redacted_and_burned(self):
        token = self.consent.prepare(UEI, KEY)
        self.blocked = True
        with self.assertRaisesRegex(PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
            self.consume(token)
        self.blocked = False
        with self.assertRaises(PermissionError):
            self.consume(token)

    def test_decline_does_not_read_storage(self):
        token = self.consent.prepare(UEI, KEY)
        with self.assertRaises(PermissionError):
            self.consume(token, confirmed=1)
        self.assertEqual(self.calls, 1)
        with self.assertRaises(PermissionError):
            self.consume(token)

    def test_expiry_and_revision(self):
        token = self.consent.prepare(UEI, KEY)
        self.now = 30_000_000_000
        with self.assertRaises(PermissionError):
            self.consume(token)
        token = self.consent.prepare(UEI, KEY)
        self.revision += 1
        with self.assertRaises(PermissionError):
            self.consume(token)

    def test_foreign_thread_cannot_burn(self):
        token = self.consent.prepare(UEI, KEY)
        with ThreadPoolExecutor(max_workers=1) as pool:
            with self.assertRaises(PermissionError):
                pool.submit(self.consume, token).result()
        self.assertTrue(self.consume(token)['consent_matched'])

    def test_failed_prepare_invalidates_previous(self):
        token = self.consent.prepare(UEI, KEY)
        self.blocked = True
        with self.assertRaises(PermissionError):
            self.consent.prepare(UEI, KEY)
        self.blocked = False
        with self.assertRaises(PermissionError):
            self.consume(token)

    def test_prepare_rejects_revision_change_during_scope(self):
        def changing_scope(uei, key):
            result = self.scope(uei, key)
            self.revision += 1
            return result
        consent = CanonicalRegistrationConsent(changing_scope, lambda: self.revision,
                                               clock=lambda: self.now)
        with self.assertRaisesRegex(PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
            consent.prepare(UEI, KEY)

    def test_prepare_rejects_revision_change_between_scope_and_sampling(self):
        calls = 0
        def state():
            nonlocal calls
            calls += 1
            return 1 if calls <= 2 else 2
        consent = CanonicalRegistrationConsent(self.scope, state, clock=lambda: self.now)
        with self.assertRaisesRegex(PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
            consent.prepare(UEI, KEY)

    def test_invalid_initial_revision_does_not_read_scope(self):
        self.revision = True
        with self.assertRaisesRegex(PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
            self.consent.prepare(UEI, KEY)
        self.assertEqual(self.calls, 0)

    def test_consume_scope_revision_change_burns_preview(self):
        def changing_scope(uei, key):
            result = self.scope(uei, key)
            if self.calls == 2:
                self.revision += 1
            return result
        consent = CanonicalRegistrationConsent(changing_scope, lambda: self.revision,
                                               clock=lambda: self.now)
        token = consent.prepare(UEI, KEY)
        with self.assertRaisesRegex(PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
            consent.consume(token, uei=UEI, api_key=KEY, confirmed=True)
        with self.assertRaises(PermissionError):
            consent.consume(token, uei=UEI, api_key=KEY, confirmed=True)
        self.assertEqual(self.calls, 2)

    def test_invalid_token_burns_before_scope_access(self):
        for bad in (None, True, 'é' * 32, '0' * 31, object()):
            with self.subTest(bad=type(bad).__name__):
                token = self.consent.prepare(UEI, KEY)
                calls = self.calls
                with self.assertRaisesRegex(PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
                    self.consume(bad)
                self.assertEqual(self.calls, calls)
                with self.assertRaises(PermissionError):
                    self.consume(token)
                self.assertEqual(self.calls, calls)

    def test_mismatched_well_formed_token_burns_before_scope_access(self):
        token = self.consent.prepare(UEI, KEY)
        wrong = ('1' if token[0] == '0' else '0') + token[1:]
        with self.assertRaisesRegex(PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
            self.consume(wrong)
        self.assertEqual(self.calls, 1)
        with self.assertRaises(PermissionError):
            self.consume(token)
        self.assertEqual(self.calls, 1)

    def test_revoked_revision_burns_before_scope_access(self):
        token = self.consent.prepare(UEI, KEY)
        self.revision += 1
        with self.assertRaisesRegex(PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
            self.consume(token)
        self.assertEqual(self.calls, 1)
        self.revision -= 1
        with self.assertRaises(PermissionError):
            self.consume(token)
        self.assertEqual(self.calls, 1)
