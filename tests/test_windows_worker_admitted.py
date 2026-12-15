import unittest
from unittest.mock import Mock, patch

from nexus_exchange import windows_worker_admitted as admitted


class FixtureStore:
    def __init__(self):
        self.require_reserved_ticket = Mock()


class AdmittedWorkerTests(unittest.TestCase):
    def setUp(self):
        self.db = object()
        self.store = FixtureStore()
        self.ticket = dict(plan_id='a'*64, reservation_id='b'*64,
                           request_sha256='c'*64, attempt=1)
        self.pin = 'd'*64
        self.halt = Mock(return_value=False)
        self.write = Mock()
        self.close = Mock()
        self.frame = b'fixture'
        self.addCleanup(patch.stopall)
        patch.object(admitted, 'AdvisoryAttemptStore', FixtureStore).start()
        self.open = patch.object(admitted, 'open_staged_generate').start()
        self.check = patch.object(admitted, 'require_active_worker_binding').start()
        self.bind = patch.object(admitted, '_bind_staged_claimed_member').start()

    def attach(self, **changes):
        opts = dict(marker_db=self.db, store=self.store, ticket=self.ticket,
                    halt_check=self.halt, frame=self.frame,
                    expected_body_sha256=self.pin, write_chunk=self.write,
                    close_writer=self.close, approved=True)
        return admitted._bind_admitted_staged_member(**dict(opts, **changes))

    def guard(self):
        return self.bind.call_args.kwargs['halt_check']

    def test_exact_binding_and_guard_forwarded_without_recovery(self):
        original = dict(self.ticket)
        self.assertIs(self.attach(), self.bind.return_value)
        self.open.assert_called_once_with(self.frame, original, self.pin)
        self.assertEqual(self.check.call_count, 2)
        self.assertIs(self.bind.call_args.kwargs['with_recovery'], False)
        self.ticket['attempt'] = 3
        self.assertIs(self.guard()(), False)
        self.assertEqual(self.check.call_count, 4)
        self.check.assert_called_with(self.db, original, self.pin)
        self.store.require_reserved_ticket.assert_called_with(original)

    def test_missing_binding_or_halt_denies_before_bind(self):
        self.check.side_effect = PermissionError('missing binding')
        with self.assertRaises(PermissionError):
            self.attach()
        self.check.reset_mock(side_effect=True)
        self.halt.return_value = None
        with self.assertRaises(PermissionError):
            self.attach()
        self.check.assert_not_called()
        self.bind.assert_not_called()

    def test_drift_after_ledger_read_denies_before_bind(self):
        self.check.side_effect = [None, PermissionError('drift')]
        with self.assertRaises(PermissionError):
            self.attach()
        self.bind.assert_not_called()

    def test_later_poll_detects_binding_loss_and_halt(self):
        self.attach()
        self.check.side_effect = PermissionError('binding lost')
        with self.assertRaises(PermissionError):
            self.guard()()
        self.check.reset_mock(side_effect=True)
        self.halt.side_effect = [False, True]
        self.assertIs(self.guard()(), True)
        self.assertEqual(self.check.call_count, 2)

    def test_no_consent_invalid_frame_or_wrong_store_denies(self):
        for value in (None, False, 1):
            with self.assertRaises(PermissionError):
                self.attach(approved=value)
        with self.assertRaises(TypeError):
            self.attach(store=object())
        self.open.side_effect = ValueError('bad frame')
        with self.assertRaises(ValueError):
            self.attach()
        self.check.assert_not_called()
        self.bind.assert_not_called()
        self.write.assert_not_called()

    def test_post_read_unknown_halt_denies(self):
        self.halt.side_effect = [False, 0]
        with self.assertRaises(PermissionError):
            self.attach()
        self.bind.assert_not_called()
