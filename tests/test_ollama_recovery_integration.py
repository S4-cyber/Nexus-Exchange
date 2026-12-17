import sqlite3
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from nexus_exchange import advisory_launch_marker as marker
from nexus_exchange.advisory_attempts import AdvisoryAttemptStore
from nexus_exchange.ollama_armed import initialize_dispatch_claims, claim_armed_generate
from nexus_exchange.ollama_recovery import inspect_claimed_recovery
from nexus_exchange.ollama_bound_reconciliation import inspect_bound_reconciliation
from nexus_exchange.ollama_worker_admission import initialize_worker_bindings, claim_worker_binding
from hashlib import sha256
from test_context_packet import NOW, snapshot
from test_advisory_current_scope_integration import refresh
from test_local_advisory_integration import MODEL, wire


class ClaimedRecoveryIntegrationTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name)
        self.db = sqlite3.connect(self.path / 'events.sqlite3', isolation_level=None)
        self.addCleanup(self.db.close)
        marker.initialize(self.db)
        initialize_dispatch_claims(self.db)
        initialize_worker_bindings(self.db)
        self.store = AdvisoryAttemptStore(self.path / 'local-advisory.sqlite3')
        self.addCleanup(self.store.db.close)
        self.original = snapshot(held=True, reference=True)
        self.current = refresh(self.original)
        self.now = NOW + timedelta(microseconds=100)
        self.reserved = self.store.reserve(self.original, MODEL, now=NOW,
                                           approved=True, halted=False)
        self.ticket = self.reserved['ticket']
        marker.arm(self.db, self.ticket['reservation_id'])

    def inspect(self, ticket=None, halted=True):
        return inspect_claimed_recovery(self.db, self.store,
            self.ticket if ticket is None else ticket, halted=halted)

    def claim(self):
        return claim_armed_generate(self.db, self.store, self.ticket, self.original,
            self.current, 'qwen3:14b', MODEL, now=self.now, approved=True, halted=False)

    def assert_held(self, result):
        self.assertIs(result['requires_reconciliation'], True)
        for flag in ('dispatch_permitted', 'worker_drained', 'clear_permitted',
                     'retry_permitted', 'external_authority'):
            self.assertIs(result[flag], False)

    def test_unclaimed_reserved_is_read_only_and_held(self):
        self.db.execute('PRAGMA query_only=ON')
        self.store.db.execute('PRAGMA query_only=ON')
        counts = self.db.total_changes, self.store.db.total_changes
        result = self.inspect()
        self.assertEqual(result['claim_state'], 'NO_CLAIM_RECORDED')
        self.assertEqual(result['ledger_state'], 'RESERVED')
        self.assertIsNone(result['body_sha256'])
        self.assert_held(result)
        self.assertEqual(counts, (self.db.total_changes, self.store.db.total_changes))
        marker.require_armed(self.db, self.ticket['reservation_id'])
        self.assertFalse(self.store.db.in_transaction)

    def test_claimed_interrupted_is_not_retry_or_clear_permission(self):
        self.claim()
        before = self.inspect()
        self.assertEqual(before['claim_state'], 'CLAIM_RECORDED')
        self.store.recover_interrupted(self.ticket['plan_id'], now=self.now,
            halted=True, exclusive_owner=True, worker_drained=True)
        after = self.inspect()
        self.assertEqual(after['ledger_state'], 'INTERRUPTED')
        self.assertEqual(after['failure_reason'], 'INTERRUPTED')
        self.assertEqual(after['body_sha256'], before['body_sha256'])
        self.assert_held(after)

    def test_rejects_mismatched_or_nonlatest_ticket(self):
        with self.assertRaises(ValueError):
            self.inspect(dict(self.ticket, plan_id='e'*64))
        self.store.fail(self.ticket, 'TIMEOUT', now=self.now,
                        approved=True, halted=False, worker_drained=True)
        self.store.reserve(self.current, MODEL, now=self.now,
                           approved=True, halted=False)
        with self.assertRaises(ValueError):
            self.inspect()

    def test_rejects_unhalted_or_ambiguous_storage(self):
        for halted in (False, None, 1):
            with self.subTest(halted=halted), self.assertRaises(PermissionError):
                self.inspect(halted=halted)
        plan = self.ticket['plan_id']
        self.store.db.execute(
            'INSERT INTO main.advisory_attempts_v1 SELECT CAST(plan_id AS BLOB),payload,digest '
            'FROM main.advisory_attempts_v1 WHERE plan_id=?', (plan,))
        with self.assertRaises(ValueError):
            self.inspect()

    def test_review_without_claim_is_inconsistent(self):
        request = self.reserved['request']
        self.store.complete_current(self.ticket, request, self.original, self.current,
            wire(request, []), now=self.now, approved=True, halted=False, worker_drained=True)
        with self.assertRaises(PermissionError):
            self.inspect()

    def test_claimed_review_stays_held(self):
        request, _ = self.claim()
        self.store.complete_current(self.ticket, request, self.original, self.current,
            wire(request, []), now=self.now, approved=True, halted=False, worker_drained=True)
        result = self.inspect()
        self.assertEqual(result['ledger_state'], 'REVIEWED')
        self.assertEqual(result['claim_state'], 'CLAIM_RECORDED')
        self.assert_held(result)

    def test_bound_reconciliation_across_real_databases(self):
        before = inspect_bound_reconciliation(self.db, self.store, self.ticket, halted=True)
        self.assertEqual(before['binding_state'], 'NO_DISPATCH')
        _, raw = self.claim()
        claimed = inspect_bound_reconciliation(self.db, self.store, self.ticket, halted=True)
        self.assertEqual(claimed['binding_state'], 'DISPATCH_ONLY')
        claim_worker_binding(self.db, self.ticket, sha256(raw).hexdigest(),
                             approved=True, halted=False)
        self.db.execute('PRAGMA query_only=ON')
        self.store.db.execute('PRAGMA query_only=ON')
        counts = self.db.total_changes, self.store.db.total_changes
        bound = inspect_bound_reconciliation(self.db, self.store, self.ticket, halted=True)
        self.assertEqual(bound['binding_state'], 'BINDING_RECORDED')
        self.assertEqual(bound['body_sha256'], sha256(raw).hexdigest())
        self.assert_held(bound)
        self.assertEqual(counts, (self.db.total_changes, self.store.db.total_changes))

    def test_bound_reconciliation_rejects_review_without_binding(self):
        request, raw = self.claim()
        self.store.complete_current(self.ticket, request, self.original, self.current,
            wire(request, []), now=self.now, approved=True, halted=False, worker_drained=True)
        with self.assertRaises(PermissionError):
            inspect_bound_reconciliation(self.db, self.store, self.ticket, halted=True)
        # This is diagnostic rejection, not a repair. Never add a retroactive binding.
        self.assertIsNone(self.db.execute(
            'SELECT 1 FROM main.advisory_worker_binding_v1').fetchone())
