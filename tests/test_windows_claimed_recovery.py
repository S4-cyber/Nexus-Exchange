"""Real disk claims and owner drain policy; mocked native and ledger boundaries."""
import hashlib
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import Mock, patch

from nexus_exchange import advisory_launch_marker as marker
from nexus_exchange.advisory_attempts import AdvisoryAttemptStore
from nexus_exchange.ollama_armed import initialize_dispatch_claims
from nexus_exchange.windows_worker_run import _BoundWorkerRun, WorkerRunDenied
from nexus_exchange import windows_worker_reservation as binding


class ClaimedDrainRecoveryTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / 'marker.sqlite3'
        self.db = sqlite3.connect(self.path, isolation_level=None)
        self.addCleanup(self.db.close)
        marker.initialize(self.db)
        initialize_dispatch_claims(self.db)
        self.ticket = dict(plan_id='a'*64, attempt=1, reservation_id='b'*64,
                           request_sha256='c'*64)
        self.body = b'owned synthetic request'
        self.digest = hashlib.sha256(self.body).hexdigest()
        marker.arm(self.db, self.ticket['reservation_id'])
        self.db.execute('INSERT INTO main.advisory_dispatch_v1 VALUES (?,?,?)',
                        (self.ticket['reservation_id'], self.ticket['request_sha256'], self.digest))
        self.store = object.__new__(AdvisoryAttemptStore)
        ledger = patch.object(AdvisoryAttemptStore, 'require_reserved_ticket', autospec=True)
        ledger.start()
        self.addCleanup(ledger.stop)
        recovery = patch.object(AdvisoryAttemptStore, 'inspect_recovery_ticket', autospec=True)
        self.read = recovery.start()
        self.addCleanup(recovery.stop)
        self.row = dict(self.ticket, state='RESERVED', reason=None, model_sha256='d'*64)
        self.read.return_value = self.row
        self.halt = Mock(return_value=False)
        self.observe = Mock(return_value=True)

        def factory(**kwargs):
            return _BoundWorkerRun(job=Mock(), launch=Mock(), observe=self.observe,
                exited=lambda: True, latch=kwargs['latch'], timeout_ms=1000)

        with patch.object(_BoundWorkerRun, 'bind_created_member', side_effect=factory):
            self.runner, self.latch, self.inspect = binding._bind_claimed_member_with_recovery(
                marker_db=self.db, store=self.store, ticket=self.ticket, halt_check=self.halt,
                prepared_body=self.body, job=object(), process_handle=20, thread_handle=30,
                contains=Mock(), resume=Mock(), exited=Mock(), timeout_ms=1000)

    def drained(self):
        self.assertEqual(self.runner.run(approved=True), 'EXIT_OBSERVED')
        self.halt.return_value = True

    def test_requires_finished_drain_and_durable_halt(self):
        with self.assertRaises(WorkerRunDenied):
            self.inspect()
        self.read.assert_not_called()
        self.runner.run(approved=True)
        with self.assertRaises(PermissionError):
            self.inspect()
        self.read.assert_not_called()

    def test_pinned_claim_inspection_read_only_and_no_authority(self):
        self.drained()
        original = dict(self.ticket)
        self.ticket['request_sha256'] = 'e'*64
        before = self.db.total_changes
        result = self.inspect()
        self.assertEqual(result['body_sha256'], self.digest)
        self.assertEqual(result['claim_state'], 'CLAIM_RECORDED')
        self.assertEqual(result['ledger_state'], 'RESERVED')
        self.assertTrue(result['requires_reconciliation'])
        for flag in ('dispatch_permitted', 'worker_drained', 'clear_permitted',
                     'retry_permitted', 'external_authority'):
            self.assertIs(result[flag], False)
        self.assertEqual(self.observe.call_count, 3)
        self.assertEqual(self.read.call_count, 4)
        self.read.assert_called_with(self.store, original, halted=True)
        self.assertEqual(self.db.total_changes, before)
        self.assertFalse(self.db.in_transaction)

    def test_missing_or_changed_claim_denied_after_drain(self):
        self.drained()
        self.db.execute('UPDATE main.advisory_dispatch_v1 SET body_sha256=?', ('e'*64,))
        with self.assertRaises(PermissionError):
            self.inspect()
        self.db.execute('DELETE FROM main.advisory_dispatch_v1')
        with self.assertRaises(PermissionError):
            self.inspect()

    def test_claim_drift_during_fresh_drain_observation_denied(self):
        self.drained()
        other = sqlite3.connect(self.path, isolation_level=None)
        self.addCleanup(other.close)
        def observe():
            if self.observe.call_count == 3:
                other.execute('UPDATE main.advisory_dispatch_v1 SET body_sha256=?', ('e'*64,))
            return True
        self.observe.side_effect = observe
        with self.assertRaises(PermissionError):
            self.inspect()

    def test_ledger_drift_between_snapshots_denied(self):
        self.drained()
        self.read.side_effect = [self.row, self.row, dict(self.row, state='INTERRUPTED'),
                                 dict(self.row, state='INTERRUPTED')]
        with self.assertRaises(PermissionError):
            self.inspect()

    def test_halt_drift_denied(self):
        self.drained()
        self.halt.side_effect = [True, False]
        with self.assertRaises(PermissionError):
            self.inspect()

    def test_foreign_thread_denied_before_db_access(self):
        self.drained()
        errors = []
        def foreign():
            try:
                self.inspect()
            except PermissionError:
                errors.append('denied')
        thread = Thread(target=foreign)
        thread.start()
        thread.join()
        self.assertEqual(errors, ['denied'])
        self.read.assert_not_called()
        self.inspect()

    def test_failed_fresh_observation_quarantines_runner(self):
        self.drained()
        self.observe.return_value = False
        with self.assertRaises(WorkerRunDenied):
            self.inspect()
        self.observe.return_value = True
        with self.assertRaises(WorkerRunDenied):
            self.inspect()
        self.read.assert_not_called()
