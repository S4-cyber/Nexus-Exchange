from datetime import datetime, timezone
from threading import Thread
from unittest import TestCase
from unittest.mock import patch

from nexus_exchange.sam_recovery_consent import RecoveryConsent

NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)
MODULE = 'nexus_exchange.sam_recovery_consent.'
PIN = dict(pin='a' * 64, as_of_utc_seconds=1796428800, open_state='CLAIMED',
           external_authority=False, dispatch_enabled=False)


class RecoveryConsentTests(TestCase):
    def setUp(self):
        self.revision, self.tick, self.halted, self.contained = 1, 100, True, True
        self.budget = object()
        self.preview = self.start_patch('preview_interruption', return_value=dict(PIN))
        self.recover = self.start_patch('recover_interruption', side_effect=self.finish)
        self.bridge = RecoveryConsent(self.budget, lambda: self.revision,
                                      lambda: self.halted, lambda: self.contained,
                                      clock=lambda: self.tick)

    def start_patch(self, name, **kw):
        p = patch(MODULE + name, **kw)
        self.addCleanup(p.stop)
        return p.start()

    def finish(self, budget, preview, now, **kw):
        self.assertIs(budget, self.budget)
        self.assertEqual(preview, PIN)
        self.assertIs(kw['approved'], True)
        if not kw['halted_check']() or not kw['containment_check']():
            raise PermissionError('fixture denied')
        return {'outcome': 'INTERRUPTED', 'external_authority': False,
                'dispatch_enabled': False, 'containment_independently_verified': False}

    def prepare(self):
        report = self.bridge.prepare(NOW)
        self.assertNotIn(PIN['pin'], repr(report))
        self.assertIs(report['external_authority'], False)
        return report['token']

    def consume(self, token, confirmed=True):
        return self.bridge.consume(token, NOW, confirmed=confirmed)

    def test_single_use_original_preview(self):
        token = self.prepare()
        self.preview.return_value['pin'] = 'b' * 64
        self.assertEqual(self.consume(token)['outcome'], 'INTERRUPTED')
        with self.assertRaises(PermissionError):
            self.consume(token)
        self.recover.assert_called_once()

    def test_wrong_token_or_non_boolean_approval_burns_preview(self):
        for bad_token, approved in [('0' * 32, True), (None, 1)]:
            token = self.prepare()
            with self.assertRaises(PermissionError):
                self.consume(bad_token or token, approved)
            with self.assertRaises(PermissionError):
                self.consume(token)
        self.recover.assert_not_called()

    def test_revision_halt_and_monotonic_expiry(self):
        for attr, value in [('revision', 2), ('halted', False), ('tick', 30_000_000_100), ('tick', 99)]:
            token = self.prepare()
            old = getattr(self, attr)
            setattr(self, attr, value)
            with self.assertRaises(PermissionError):
                self.consume(token)
            setattr(self, attr, old)
        self.recover.assert_not_called()

    def test_preview_time_is_included_in_deadline(self):
        def slow(*args, **kwargs):
            self.tick += 30_000_000_000
            return dict(PIN)
        self.preview.side_effect = slow
        with self.assertRaises(PermissionError):
            self.prepare()
        self.recover.assert_not_called()

    def test_containment_not_required_for_preview_but_required_for_recovery(self):
        self.contained = False
        token = self.prepare()
        with self.assertRaises(PermissionError):
            self.consume(token)
        self.recover.assert_not_called()

    def test_transaction_callbacks_recheck_revision_and_expiry(self):
        for attr, value in [('revision', 2), ('tick', 30_000_000_100), ('contained', False)]:
            token = self.prepare()
            old = getattr(self, attr)
            def changed(*args, **kw):
                self.assertIs(kw['halted_check'](), True)
                setattr(self, attr, value)
                self.assertIs(kw['containment_check'](), False)
                raise PermissionError('private fixture detail')
            self.recover.side_effect = changed
            with self.assertRaisesRegex(PermissionError, '^SAM_RECOVERY_CONSENT_DENIED$'):
                self.consume(token)
            setattr(self, attr, old)

    def test_foreign_thread_does_not_burn_owner_token(self):
        token = self.prepare()
        denied = []
        def foreign():
            try:
                self.consume(token)
            except PermissionError:
                denied.append(True)
        thread = Thread(target=foreign)
        thread.start()
        thread.join()
        self.assertEqual(denied, [True])
        self.assertEqual(self.consume(token)['outcome'], 'INTERRUPTED')

    def test_reentrant_callback_denied_and_cancel_invalidates(self):
        token = self.prepare()
        self.bridge.cancel()
        with self.assertRaises(PermissionError):
            self.consume(token)
        token = self.prepare()
        def reenter(*args, **kw):
            self.bridge.prepare(NOW)
        self.recover.side_effect = reenter
        with self.assertRaises(PermissionError):
            self.consume(token)
        with self.assertRaises(PermissionError):
            self.consume(token)

    def test_initial_state_latency_charged_before_halt_or_preview(self):
        def slow_state():
            self.tick += 30_000_000_000
            return self.revision
        self.bridge._state = slow_state
        with patch.object(self.bridge, '_halted', return_value=True) as halted:
            with self.assertRaises(PermissionError):
                self.prepare()
            halted.assert_not_called()
        self.preview.assert_not_called()

    def test_initial_halt_latency_charged_before_preview(self):
        def slow_halt():
            self.tick += 30_000_000_000
            return True
        self.bridge._halted = slow_halt
        with self.assertRaises(PermissionError):
            self.prepare()
        self.preview.assert_not_called()

    def test_clock_regression_during_initial_state_read_denies(self):
        def regressed_state():
            self.tick -= 1
            return self.revision
        self.bridge._state = regressed_state
        with self.assertRaises(PermissionError):
            self.prepare()
        self.preview.assert_not_called()

    def test_expired_consume_does_not_call_state_or_halt(self):
        token = self.prepare()
        self.tick += 30_000_000_000
        with patch.object(self.bridge, '_state', return_value=1) as state, \
                patch.object(self.bridge, '_halted', return_value=True) as halted:
            with self.assertRaises(PermissionError):
                self.consume(token)
            state.assert_not_called()
            halted.assert_not_called()
        self.recover.assert_not_called()
        with self.assertRaises(PermissionError):
            self.consume(token)

    def test_final_transaction_halt_latency_denies(self):
        token = self.prepare()
        def slow_halt():
            self.tick += 30_000_000_000
            return True
        # The bridge deliberately sanitizes callback errors, so separately
        # record whether the last gate actually rejected the late sample.
        observed = []
        def record_gate(*args, **kw):
            self.assertIs(kw['halted_check'](), True)
            self.bridge._halted = slow_halt
            observed.append(kw['containment_check']())
            raise PermissionError('fixture denied')
        self.recover.side_effect = record_gate
        with self.assertRaises(PermissionError):
            self.consume(token)
        self.assertEqual(observed, [False])
        with self.assertRaises(PermissionError):
            self.consume(token)


class TokenAdmissionTests(TestCase):
    def test_token_generation_drift_denied(self):
        for attr, value in [('tick', 30_000_000_100), ('tick', 99), ('revision', 2), ('halted', False)]:
            with self.subTest(attr=attr, value=value):
                self.tick, self.revision, self.halted = 100, 1, True
                bridge = RecoveryConsent(object(), lambda: self.revision, lambda: self.halted,
                                         lambda: True, clock=lambda: self.tick)
                def entropy(_):
                    setattr(self, attr, value)
                    return 'f' * 32
                with patch('nexus_exchange.sam_recovery_consent.preview_interruption', return_value={'open_state':'CLAIMED'}), \
                     patch('nexus_exchange.sam_recovery_consent.recover_interruption') as recover, \
                     patch('nexus_exchange.sam_recovery_consent.secrets.token_hex', side_effect=entropy):
                    with self.assertRaises(PermissionError):
                        bridge.prepare(None)
                    self.tick, self.revision, self.halted = 100, 1, True
                    with self.assertRaises(PermissionError):
                        bridge.consume('f' * 32, None, confirmed=True)
                    recover.assert_not_called()

    def test_invalid_entropy_denied(self):
        for token in (None, 'x' * 32, 'F' * 32, 'a' * 31):
            with self.subTest(token=token):
                bridge = RecoveryConsent(object(), lambda: 1, lambda: True, lambda: True, clock=lambda: 100)
                with patch('nexus_exchange.sam_recovery_consent.preview_interruption', return_value={'open_state':'CLAIMED'}), \
                     patch('nexus_exchange.sam_recovery_consent.secrets.token_hex', return_value=token):
                    with self.assertRaises(PermissionError):
                        bridge.prepare(None)

    def test_valid_entropy_still_local(self):
        bridge = RecoveryConsent(object(), lambda: 1, lambda: True, lambda: True, clock=lambda: 100)
        with patch('nexus_exchange.sam_recovery_consent.preview_interruption', return_value={'open_state':'CLAIMED'}), \
             patch('nexus_exchange.sam_recovery_consent.secrets.token_hex', return_value='f' * 32):
            self.assertEqual(bridge.prepare(None), dict(token='f'*32, open_state='CLAIMED', external_authority=False, dispatch_enabled=False))
