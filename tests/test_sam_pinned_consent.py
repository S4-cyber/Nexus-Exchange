from concurrent.futures import ThreadPoolExecutor
from unittest import TestCase
from unittest.mock import patch

from nexus_exchange.sam_pinned_consent import PinnedRegistrationConsent

PIN = 'a' * 64


class PinnedConsentTests(TestCase):
    def setUp(self):
        self.stamp = 0
        self.revision = 1
        self.halted = False
        self.budget = object()
        self.consent = PinnedRegistrationConsent(
            self.budget, lambda: self.revision, lambda: self.halted,
            clock=lambda: self.stamp)
        for name, result in [('preview_admission', PIN), ('reserve_and_claim', {'dispatch_enabled': False})]:
            p = patch('nexus_exchange.sam_pinned_consent.' + name, return_value=result)
            setattr(self, name, p.start())
            self.addCleanup(p.stop)

    def prepare(self):
        return self.consent.prepare('entity', 'key', None)

    def claim(self, token, **changes):
        return self.consent.consume_and_claim(token, uei='entity', api_key='key', now=None,
                                              **(dict(confirmed=True, quota_confirmed=True) | changes))

    def test_original_pin_only_and_replay(self):
        token = self.prepare()
        self.preview_admission.return_value = 'b' * 64
        self.assertEqual(self.claim(token), {'dispatch_enabled': False})
        self.assertEqual(self.reserve_and_claim.call_args.kwargs['pin'], PIN)
        self.preview_admission.assert_called_once()
        with self.assertRaises(PermissionError):
            self.claim(token)
        self.reserve_and_claim.assert_called_once()

    def test_denied_quota_burns_token(self):
        token = self.prepare()
        with self.assertRaises(PermissionError):
            self.claim(token, quota_confirmed=1)
        with self.assertRaises(PermissionError):
            self.claim(token)
        self.reserve_and_claim.assert_not_called()

    def test_revision_and_expiry(self):
        token = self.prepare()
        self.revision += 1
        with self.assertRaises(PermissionError):
            self.claim(token)
        token = self.prepare()
        self.stamp += 30_000_000_000
        with self.assertRaises(PermissionError):
            self.claim(token)
        self.reserve_and_claim.assert_not_called()

    def test_expiry_during_transaction_check(self):
        token = self.prepare()
        def reserve(*args, halt_check, **kwargs):
            self.assertFalse(halt_check())
            self.stamp += 30_000_000_000
            self.assertTrue(halt_check())
            raise PermissionError('denied')
        self.reserve_and_claim.side_effect = reserve
        with self.assertRaises(PermissionError):
            self.claim(token)
        with self.assertRaises(PermissionError):
            self.claim(token)

    def test_foreign_thread_does_not_burn(self):
        token = self.prepare()
        with ThreadPoolExecutor(max_workers=1) as pool:
            with self.assertRaises(PermissionError):
                pool.submit(self.claim, token).result()
        self.claim(token)
        self.reserve_and_claim.assert_called_once()

    def test_halt_and_reentrant_callback(self):
        token = self.prepare()
        self.halted = True
        with self.assertRaises(PermissionError):
            self.claim(token)
        self.halted = False
        self.preview_admission.side_effect = lambda *args: self.prepare()
        with self.assertRaises(PermissionError):
            self.prepare()
        self.reserve_and_claim.assert_not_called()

    def test_prepare_rejects_clock_regression_in_nested_consent(self):
        self.consent._clock = iter((100, 200, 300, 250)).__next__
        with self.assertRaises(PermissionError):
            self.prepare()
        self.reserve_and_claim.assert_not_called()

    def test_prepare_rejects_revision_change_in_nested_consent(self):
        def stamp():
            value = next(ticks)
            if value == 400:
                self.revision = 2
            return value
        ticks = iter((100, 200, 300, 400, 500))
        self.consent._clock = stamp
        with self.assertRaises(PermissionError):
            self.prepare()
        self.reserve_and_claim.assert_not_called()

    def test_claim_rejects_regression_between_consent_and_admission(self):
        # Two outer and three inner prepare samples, then three inner
        # consume samples; inject rollback at the outer admission sample.
        ticks = iter((100, 200, 300, 400, 500, 600, 700, 800, 750))
        samples = []
        def clock():
            value = next(ticks)
            samples.append(value)
            return value
        self.consent._clock = clock
        token = self.prepare()
        self.assertEqual(samples, [100, 200, 300, 400, 500])
        with self.assertRaises(PermissionError):
            self.claim(token)
        self.assertEqual(samples, [100, 200, 300, 400, 500, 600, 700, 800, 750])
        self.reserve_and_claim.assert_not_called()

    def test_transaction_checks_cannot_restore_time_budget(self):
        self.stamp = 100
        token = self.prepare()
        self.stamp = 300
        observations = []
        def reserve(*args, halt_check, **kwargs):
            observations.append(halt_check())
            self.stamp = 200
            observations.append(halt_check())
            raise PermissionError('denied')
        self.reserve_and_claim.side_effect = reserve
        with self.assertRaises(PermissionError):
            self.claim(token)
        with self.assertRaises(PermissionError):
            self.claim(token)
        self.reserve_and_claim.assert_called_once()
        self.assertEqual(observations, [False, True])

    def test_prepare_cannot_renew_original_lifetime(self):
        self.consent._clock = iter((100, 200, 30_000_000_100)).__next__
        with self.assertRaises(PermissionError):
            self.prepare()
        self.reserve_and_claim.assert_not_called()
