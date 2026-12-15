import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nexus_exchange import advisory_launch_marker as marker
from nexus_exchange import ollama_armed as armed
from nexus_exchange import ollama_ledger as ledger

TOKEN = 'a' * 64
PLAN = 'b' * 64
REQUEST = 'c' * 64
MODEL = 'd' * 64
BODY = b'bounded synthetic generate request'


class ClaimedCompletionTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / 'events.sqlite3'
        self.db = self.connect()
        marker.initialize(self.db)
        armed.initialize_dispatch_claims(self.db)
        marker.arm(self.db, TOKEN)
        self.ticket = dict(reservation_id=TOKEN, plan_id=PLAN,
                           request_sha256=REQUEST, attempt=1)
        self.request = dict(request_sha256=REQUEST, model_sha256=MODEL)
        self.store, self.original, self.current, self.now = object(), object(), object(), object()
        prep = patch.object(armed, 'prepare_reserved_generate',
                            return_value=(self.request, BODY))
        self.prep = prep.start()
        self.addCleanup(prep.stop)
        finish = patch.object(ledger, 'complete_captured_current',
                              return_value={'state': 'REVIEWED', 'external_authority': False})
        self.finish = finish.start()
        self.addCleanup(finish.stop)

    def connect(self):
        db = sqlite3.connect(self.path, isolation_level=None, timeout=.05)
        self.addCleanup(db.close)
        return db

    def claim(self):
        armed.claim_armed_generate(self.db, self.store, self.ticket, self.original,
            self.current, 'qwen3:4b', MODEL, now=self.now, approved=True, halted=False)
        self.prep.reset_mock()

    def complete(self, **changes):
        opts = dict(expected_model='qwen3:4b', expected_model_sha256=MODEL,
                    inventory_before=b'before', inventory_after=b'after', now=self.now,
                    approved=True, halted=False, worker_drained=True)
        return ledger.complete_claimed_current(self.db, self.store, self.ticket,
            self.original, self.current, b'captured', **dict(opts, **changes))

    def test_exact_claim_reopens_and_forwards_review(self):
        self.claim()
        self.db.close()
        self.db = self.connect()
        before = self.db.total_changes
        result = self.complete(history_pin='old', current_history_pin='new')
        self.assertEqual(result, {'state': 'REVIEWED', 'external_authority': False})
        self.finish.assert_called_once_with(self.store, self.ticket, self.request,
            self.original, self.current, b'captured', expected_model='qwen3:4b',
            expected_model_sha256=MODEL, inventory_before=b'before', inventory_after=b'after',
            now=self.now, approved=True, halted=False, worker_drained=True,
            history_pin='old', current_history_pin='new')
        self.assertEqual(self.db.total_changes, before)
        self.assertEqual(armed.inspect_armed_dispatch(self.db, self.ticket)['state'], 'CLAIM_RECORDED')
        marker.require_armed(self.db, TOKEN)

    def test_missing_claim_withholds_completion(self):
        with self.assertRaises(PermissionError):
            self.complete()
        self.prep.assert_not_called()
        self.finish.assert_not_called()

    def test_rebuilt_wire_differs_despite_equal_request_pin(self):
        self.claim()
        self.prep.return_value = (self.request, b'changed model or options')
        with self.assertRaises(ValueError):
            self.complete()
        self.finish.assert_not_called()
        marker.require_armed(self.db, TOKEN)

    def test_rebuilt_request_pin_mismatch_withholds_completion(self):
        self.claim()
        self.prep.return_value = (dict(self.request, request_sha256='e'*64), BODY)
        with self.assertRaises(ValueError):
            self.complete()
        self.finish.assert_not_called()

    def test_marker_or_claim_drift_during_rebuild_withholds_completion(self):
        self.claim()
        other = self.connect()
        def change(*args, **kwargs):
            other.execute('UPDATE main.advisory_dispatch_v1 SET body_sha256=?', ('e'*64,))
            return self.request, BODY
        self.prep.side_effect = change
        with self.assertRaises(PermissionError):
            self.complete()
        self.finish.assert_not_called()
        self.assertEqual(armed.inspect_armed_dispatch(self.db, self.ticket)['body_sha256'], 'e'*64)

    def test_consent_halt_and_worker_drain_are_strict(self):
        self.claim()
        for changes in ({'approved': 1}, {'approved': None}, {'halted': 0},
                        {'halted': True}, {'worker_drained': 1}, {'worker_drained': False}):
            with self.subTest(changes=changes), self.assertRaises(PermissionError):
                self.complete(**changes)
        self.prep.assert_not_called()
        self.finish.assert_not_called()

    def test_completion_rejection_does_not_clear_claim(self):
        self.claim()
        self.finish.side_effect = ValueError('captured inventory mismatch')
        with self.assertRaisesRegex(ValueError, 'captured inventory mismatch'):
            self.complete()
        self.assertEqual(armed.inspect_armed_dispatch(self.db, self.ticket)['state'], 'CLAIM_RECORDED')
        marker.require_armed(self.db, TOKEN)

    def test_corrupt_or_wrong_request_receipt_rejects_before_rebuild(self):
        self.claim()
        self.db.execute('UPDATE main.advisory_dispatch_v1 SET request_sha256=?', ('e'*64,))
        with self.assertRaises(PermissionError):
            self.complete()
        self.prep.assert_not_called()
        self.finish.assert_not_called()

    def test_wrong_model_pin_rejects(self):
        self.claim()
        with self.assertRaises(ValueError):
            self.complete(expected_model_sha256='e'*64)
        self.finish.assert_not_called()
