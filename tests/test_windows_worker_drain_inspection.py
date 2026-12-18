import unittest
from threading import Thread
from unittest.mock import Mock
from nexus_exchange.windows_worker_run import _BoundWorkerRun, WorkerRunDenied

class WorkerDrainInspectionTests(unittest.TestCase):
    def setUp(self):
        self.job = Mock()
        self.observe = Mock(return_value=True)
        self.latch = Mock()
        self.latch.halted.return_value = False
        self.runner = _BoundWorkerRun(job=self.job, launch=Mock(), observe=self.observe,
            exited=lambda: True, latch=self.latch, timeout_ms=1000)

    def test_no_observation_before_run(self):
        with self.assertRaises(WorkerRunDenied):
            self.runner._require_drained()
        self.observe.assert_not_called()

    def test_fresh_observation_and_poison_on_drift(self):
        self.assertEqual(self.runner.run(approved=True), 'EXIT_OBSERVED')
        self.runner._require_drained()
        self.assertEqual(self.observe.call_count, 2)
        self.observe.return_value = False
        with self.assertRaises(WorkerRunDenied):
            self.runner._require_drained()
        self.observe.return_value = True
        with self.assertRaises(WorkerRunDenied):
            self.runner._require_drained()
        self.assertEqual(self.observe.call_count, 3)

    def test_cleanup_error_cannot_be_promoted_to_drain(self):
        self.job.terminate.side_effect = OSError('failed')
        with self.assertRaises(WorkerRunDenied):
            self.runner.run(approved=True)
        with self.assertRaises(WorkerRunDenied):
            self.runner._require_drained()
        self.observe.assert_not_called()

    def test_poll_error_still_requires_fresh_confirmed_cleanup(self):
        with self.assertRaises(WorkerRunDenied):
            self.runner.run(approved=False)
        self.runner._require_drained()
        self.assertEqual(self.observe.call_count, 2)

    def test_foreign_thread_cannot_observe(self):
        self.runner.run(approved=True)
        errors = []
        def inspect():
            try:
                self.runner._require_drained()
            except WorkerRunDenied:
                errors.append('denied')
        t = Thread(target=inspect)
        t.start(); t.join()
        self.assertEqual(errors, ['denied'])
        self.assertEqual(self.observe.call_count, 1)
        self.runner._require_drained()

    def test_reentrant_inspection_during_run_denied(self):
        def observe():
            with self.assertRaises(WorkerRunDenied):
                self.runner._require_drained()
            return True
        self.observe.side_effect = observe
        self.runner.run(approved=True)
        self.observe.side_effect = None
        self.runner._require_drained()


class ReservationDrainInspectionTests(unittest.TestCase):
    def setUp(self):
        import sqlite3
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from nexus_exchange import advisory_launch_marker as marker
        from nexus_exchange import windows_worker_reservation as binding
        self.marker = marker
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.db = sqlite3.connect(Path(root.name) / 'marker.sqlite3', isolation_level=None)
        self.addCleanup(self.db.close)
        marker.initialize(self.db)
        self.ticket = dict(reservation_id='a' * 64, attempt=1,
                           plan_id='b' * 64, request_sha256='c' * 64)
        marker.arm(self.db, self.ticket['reservation_id'])
        self.halt = Mock(return_value=True)
        self.store = Mock()
        self.store.inspect_recovery_ticket.return_value = dict(self.ticket, state='RESERVED')
        self.observe = Mock(return_value=True)
        self.latch = Mock()
        self.latch.halted.return_value = False
        self.runner = _BoundWorkerRun(job=Mock(), launch=Mock(), observe=self.observe,
            exited=lambda: True, latch=self.latch, timeout_ms=1000)
        with patch.object(binding, '_bind_reserved_member', return_value=(self.runner, self.latch)):
            _, _, self.inspect = binding._bind_reserved_member_with_recovery(
                marker_db=self.db, store=self.store, ticket=self.ticket, halt_check=self.halt)

    def test_pre_run_denied_then_read_only_exact_ticket(self):
        with self.assertRaises(WorkerRunDenied):
            self.inspect()
        self.store.inspect_recovery_ticket.assert_not_called()
        self.runner.run(approved=True)
        before = self.db.total_changes
        original = dict(self.ticket)
        self.ticket['request_sha256'] = 'd' * 64
        report = self.inspect()
        self.assertEqual(report, dict(state='RESERVED', attempt=1, historical_only=True,
            independently_verified=False, execution_eligible=False,
            external_authority=False, dispatch_enabled=False))
        self.assertEqual(self.db.total_changes, before)
        self.assertEqual(self.observe.call_count, 3)
        self.assertEqual(self.store.inspect_recovery_ticket.call_count, 2)
        self.store.inspect_recovery_ticket.assert_called_with(original, halted=True)
        self.marker.require_armed(self.db, original['reservation_id'])

    def test_halt_drift_and_ledger_drift_denied(self):
        self.runner.run(approved=True)
        self.halt.side_effect = [True, False]
        with self.assertRaises(PermissionError):
            self.inspect()
        self.halt.side_effect = None
        self.store.inspect_recovery_ticket.side_effect = [dict(self.ticket, state='RESERVED'),
                                                          dict(self.ticket, state='INTERRUPTED')]
        with self.assertRaises(PermissionError):
            self.inspect()
        self.marker.require_armed(self.db, self.ticket['reservation_id'])

    def test_marker_loss_denied_without_ledger_read(self):
        self.runner.run(approved=True)
        self.marker.clear(self.db, self.ticket['reservation_id'])
        with self.assertRaises(PermissionError):
            self.inspect()
        self.store.inspect_recovery_ticket.assert_not_called()
