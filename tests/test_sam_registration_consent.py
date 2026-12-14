from threading import Thread
from unittest import TestCase

from nexus_exchange.sam_registration_consent import RegistrationConsent


class ConsentTests(TestCase):
    def setUp(self):
        self.revision = 4
        self.now = 100
        self.ready = True
        self.task = 'a' * 32
        self.binding = 'b' * 64
        self.consent = RegistrationConsent(self.state, clock=lambda: self.now)

    def state(self):
        return self.revision if self.ready else None

    def prepare(self):
        return self.consent.prepare(self.task, self.binding)

    def consume(self, token, **changes):
        args = dict(task=self.task, binding=self.binding, confirmed=True)
        args.update(changes)
        return self.consent.consume(token, **args)

    def test_single_use_and_no_execution_authority(self):
        token = self.prepare()
        self.assertEqual(len(token), 32)
        result = self.consume(token)
        self.assertEqual(result, {'consent_matched': True, 'external_authority': False,
                                  'dispatch_enabled': False})
        with self.assertRaises(PermissionError):
            self.consume(token)

    def test_mismatch_and_nonboolean_confirmation_burn_preview(self):
        for changes in ({'task': 'c' * 32}, {'binding': 'd' * 64}, {'confirmed': 1}):
            token = self.prepare()
            with self.assertRaises(PermissionError):
                self.consume(token, **changes)
            with self.assertRaises(PermissionError):
                self.consume(token)

    def test_revision_change_and_halt_deny(self):
        token = self.prepare()
        self.revision += 2
        with self.assertRaises(PermissionError):
            self.consume(token)
        token = self.prepare()
        self.ready = False
        with self.assertRaises(PermissionError):
            self.consume(token)
        self.ready = True
        with self.assertRaises(PermissionError):
            self.consume(token)

    def test_expiration_and_clock_regression(self):
        for delta in (30_000_000_000, -1):
            self.now = 100
            token = self.prepare()
            self.now += delta
            with self.assertRaises(PermissionError):
                self.consume(token)

    def test_cancel_and_replacement(self):
        token = self.prepare()
        self.consent.cancel()
        with self.assertRaises(PermissionError):
            self.consume(token)
        old = self.prepare()
        new = self.prepare()
        self.assertNotEqual(old, new)
        with self.assertRaises(PermissionError):
            self.consume(old)
        with self.assertRaises(PermissionError):
            self.consume(new)

    def test_foreign_thread_cannot_consume_or_cancel(self):
        token = self.prepare()
        errors = []
        def foreign():
            for operation in (lambda: self.consume(token), self.consent.cancel, self.prepare):
                try:
                    operation()
                except PermissionError:
                    errors.append(True)
        thread = Thread(target=foreign)
        thread.start()
        thread.join()
        self.assertEqual(errors, [True] * 3)
        self.assertTrue(self.consume(token)['consent_matched'])

    def test_invalid_state_and_failed_prepare_clear_old_preview(self):
        token = self.prepare()
        self.revision = True
        with self.assertRaises(PermissionError):
            self.prepare()
        self.revision = 4
        with self.assertRaises(PermissionError):
            self.consume(token)
        with self.assertRaises(PermissionError):
            self.consent.prepare('invalid', self.binding)

    def test_unknown_guard_error_redacted(self):
        def bad():
            raise RuntimeError('private local path')
        consent = RegistrationConsent(bad)
        with self.assertRaisesRegex(PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
            consent.prepare(self.task, self.binding)

    def test_expiry_during_final_state_read_burns_preview(self):
        calls = 0
        def state():
            nonlocal calls
            calls += 1
            if calls == 4:
                self.now = 100 + 30_000_000_000
            return self.revision
        self.consent = RegistrationConsent(state, clock=lambda: self.now)
        token = self.prepare()
        self.now = 100 + 29_999_999_999
        with self.assertRaises(PermissionError):
            self.consume(token)
        self.now = 100
        with self.assertRaises(PermissionError):
            self.consume(token)

    def test_preflight_expiry_during_final_state_read_burns_preview(self):
        calls = 0
        def state():
            nonlocal calls
            calls += 1
            if calls == 4:
                self.now = 100 + 30_000_000_000
            return self.revision
        self.consent = RegistrationConsent(state, clock=lambda: self.now)
        token = self.prepare()
        with self.assertRaises(PermissionError):
            self.consent.check_freshness()
        self.now = 100
        with self.assertRaises(PermissionError):
            self.consume(token)

    def test_clock_rollback_during_final_state_read_burns_preview(self):
        calls = 0
        def state():
            nonlocal calls
            calls += 1
            if calls == 4:
                self.now = 109
            return self.revision
        self.consent = RegistrationConsent(state, clock=lambda: self.now)
        token = self.prepare()
        self.now = 110
        with self.assertRaises(PermissionError):
            self.consume(token)
        self.now = 120
        with self.assertRaises(PermissionError):
            self.consume(token)

    def test_slow_prepare_does_not_issue_expired_preview(self):
        calls = 0
        def state():
            nonlocal calls
            calls += 1
            if calls == 2:
                self.now += 30_000_000_000
            return self.revision
        self.consent = RegistrationConsent(state, clock=lambda: self.now)
        with self.assertRaises(PermissionError):
            self.prepare()

    def test_slow_prepare_does_not_extend_original_deadline(self):
        calls = 0
        def state():
            nonlocal calls
            calls += 1
            if calls == 2:
                self.now += 5
            return self.revision
        self.consent = RegistrationConsent(state, clock=lambda: self.now)
        token = self.prepare()
        self.now = 100 + 30_000_000_000 - 1
        self.consent.check_freshness()
        self.now += 1
        with self.assertRaises(PermissionError):
            self.consume(token)


class EntryDeadlineTests(TestCase):
    def setUp(self):
        self.now = 100
        self.calls = 0
        self.change = None
        self.task = 'a' * 32
        self.binding = 'b' * 64
        self.consent = RegistrationConsent(self.state, clock=lambda: self.now)

    def state(self):
        self.calls += 1
        if self.change is not None:
            self.change()
        return 4

    def prepare(self):
        return self.consent.prepare(self.task, self.binding)

    def consume(self, token):
        return self.consent.consume(token, task=self.task, binding=self.binding, confirmed=True)

    def test_first_prepare_read_cannot_hide_elapsed_time(self):
        self.change = lambda: setattr(self, 'now', 100 + 30_000_000_000)
        with self.assertRaises(PermissionError):
            self.prepare()

    def test_expired_entry_denies_without_state_read(self):
        token = self.prepare()
        calls = self.calls
        self.now += 30_000_000_000
        self.change = lambda: setattr(self, 'now', 101)
        with self.assertRaises(PermissionError):
            self.consume(token)
        self.assertEqual(self.calls, calls)
        self.change = None
        self.now = 101
        with self.assertRaises(PermissionError):
            self.consume(token)

    def test_rollback_within_first_state_read(self):
        token = self.prepare()
        self.now = 110
        self.change = lambda: setattr(self, 'now', 109)
        with self.assertRaises(PermissionError):
            self.consume(token)

    def test_expiry_during_first_read_skips_second_read(self):
        token = self.prepare()
        calls = self.calls
        self.change = lambda: setattr(self, 'now', 100 + 30_000_000_000)
        with self.assertRaises(PermissionError):
            self.consent.check_freshness()
        self.assertEqual(self.calls, calls + 1)
        self.change = None
        self.now = 101
        with self.assertRaises(PermissionError):
            self.consume(token)

    def test_preflight_does_not_extend_deadline(self):
        token = self.prepare()
        self.now = 100 + 29_999_999_999
        self.consent.check_freshness()
        self.now += 1
        with self.assertRaises(PermissionError):
            self.consume(token)

    def test_valid_preview_is_local_and_one_use(self):
        token = self.prepare()
        self.assertEqual(self.consume(token), {'consent_matched': True,
                          'external_authority': False, 'dispatch_enabled': False})
        with self.assertRaises(PermissionError):
            self.consume(token)
