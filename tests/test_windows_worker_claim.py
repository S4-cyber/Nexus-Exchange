"""Exercise real durable claims and cancellation; native/ledger boundary mocked."""
import hashlib
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from nexus_exchange import advisory_launch_marker as marker
from nexus_exchange.advisory_attempts import AdvisoryAttemptStore
from nexus_exchange.ollama_armed import initialize_dispatch_claims
from nexus_exchange import windows_worker_reservation as binding


class ClaimedWorkerTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / 'events.sqlite3'
        self.db = sqlite3.connect(self.path, isolation_level=None)
        self.addCleanup(self.db.close)
        marker.initialize(self.db)
        initialize_dispatch_claims(self.db)
        self.ticket = dict(plan_id='a'*64, attempt=1, reservation_id='b'*64,
                           request_sha256='c'*64)
        marker.arm(self.db, self.ticket['reservation_id'])
        self.body = b'owned synthetic request bytes'
        self.store = object.__new__(AdvisoryAttemptStore)
        ledger = patch.object(AdvisoryAttemptStore, 'require_reserved_ticket', autospec=True)
        self.ledger = ledger.start()
        self.addCleanup(ledger.stop)
        factory = patch.object(binding._BoundWorkerRun, 'bind_created_member',
                               return_value=object())
        self.factory = factory.start()
        self.addCleanup(factory.stop)
        self.halt = Mock(return_value=False)
        self.worker = dict(job=object(), process_handle=20, thread_handle=30,
                           contains=Mock(), resume=Mock(), exited=Mock(), timeout_ms=1000)

    def record(self, body=None):
        raw = self.body if body is None else body
        self.db.execute('INSERT INTO main.advisory_dispatch_v1 VALUES (?,?,?)', (
            self.ticket['reservation_id'], self.ticket['request_sha256'],
            hashlib.sha256(raw).hexdigest()))

    def bind(self, **changes):
        opts = dict(marker_db=self.db, store=self.store, ticket=self.ticket,
                    halt_check=self.halt, prepared_body=self.body, **self.worker)
        return binding._bind_claimed_member(**dict(opts, **changes))

    def test_exact_claim_and_ticket_read_only(self):
        self.record()
        original = dict(self.ticket)
        runner, latch = self.bind()
        self.assertIs(runner, self.factory.return_value)
        self.assertIs(self.factory.call_args.kwargs['latch'], latch)
        self.ticket['request_sha256'] = 'f'*64
        before = self.db.total_changes
        self.assertFalse(latch.halted())
        self.ledger.assert_called_once_with(self.store, original)
        self.assertEqual(self.halt.call_count, 2)
        self.assertEqual(self.db.total_changes, before)
        self.assertFalse(self.db.in_transaction)

    def test_missing_claim_cancels_and_never_recovers(self):
        _, latch = self.bind()
        self.assertTrue(latch.halted())
        self.ledger.assert_not_called()
        self.record()
        self.assertTrue(latch.halted())
        self.ledger.assert_not_called()

    def test_wrong_body_cancels_before_ledger_read(self):
        self.record(body=b'different')
        _, latch = self.bind()
        self.assertTrue(latch.halted())
        self.ledger.assert_not_called()

    def test_claim_mutation_during_ledger_read_latches_stop(self):
        self.record()
        other = sqlite3.connect(self.path, isolation_level=None)
        self.addCleanup(other.close)
        self.ledger.side_effect = lambda *_: other.execute(
            'UPDATE main.advisory_dispatch_v1 SET body_sha256=?', ('e'*64,))
        _, latch = self.bind()
        self.assertTrue(latch.halted())
        self.ledger.assert_called_once()
        self.assertFalse(self.db.in_transaction)

    def test_corrupt_blob_alias_denied(self):
        self.record()
        self.db.execute('UPDATE main.advisory_dispatch_v1 SET reservation_id=CAST(reservation_id AS BLOB)')
        _, latch = self.bind()
        self.assertTrue(latch.halted())
        self.ledger.assert_not_called()

    def test_durable_halt_rechecked_after_ledger(self):
        self.record()
        self.halt.side_effect = [False, True]
        _, latch = self.bind()
        self.assertTrue(latch.halted())
        self.ledger.assert_called_once()
        self.assertEqual(self.halt.call_count, 2)

    def test_missing_ledger_latches_cancellation(self):
        self.record()
        self.ledger.side_effect = PermissionError('terminal reservation')
        _, latch = self.bind()
        self.assertTrue(latch.halted())

    def test_bad_body_rejected_before_binding(self):
        for body in (None, '', bytearray(b'a'), b'', b'a'*98305):
            with self.subTest(body_type=type(body)), self.assertRaises(ValueError):
                self.bind(prepared_body=body)
        self.factory.assert_not_called()
        self.ledger.assert_not_called()

    def test_generic_fixture_path_still_requires_only_reservation(self):
        _, latch = binding._bind_reserved_member(marker_db=self.db, store=self.store,
            ticket=self.ticket, halt_check=self.halt, **self.worker)
        self.assertFalse(latch.halted())
        self.ledger.assert_called_once()
