import unittest
from unittest.mock import Mock, patch
from nexus_exchange.advisory_fixture_transcript import FIXTURE_MODEL_SHA256
from nexus_exchange.ollama_bound_reconciliation import inspect_bound_reconciliation


class BoundReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.ticket = dict(plan_id='a'*64, reservation_id='b'*64,
                           request_sha256='c'*64, attempt=1)
        self.receipt = dict(state='BINDING_RECORDED', reservation_id='b'*64,
                            request_sha256='c'*64, body_sha256='d'*64)
        self.row = dict(self.ticket, state='RESERVED', model_sha256='e'*64, reason=None)
        self.db = object()
        self.store = Mock()
        self.store.inspect_recovery_ticket.return_value = self.row
        patcher = patch('nexus_exchange.ollama_bound_reconciliation.inspect_worker_binding',
                        return_value=self.receipt)
        self.read = patcher.start()
        self.addCleanup(patcher.stop)

    def inspect(self, halted=True):
        return inspect_bound_reconciliation(self.db, self.store, self.ticket, halted=halted)

    def test_all_states_are_historical_only(self):
        for state in ('NO_DISPATCH', 'DISPATCH_ONLY', 'BINDING_RECORDED'):
            self.receipt['state'] = state
            self.receipt['body_sha256'] = None if state == 'NO_DISPATCH' else 'd'*64
            result = self.inspect()
            self.assertEqual(result['binding_state'], state)
            self.assertEqual(result['ledger_state'], 'RESERVED')
            self.assertIs(result['requires_reconciliation'], True)
            for flag in ('dispatch_permitted', 'worker_drained', 'clear_permitted',
                         'retry_permitted', 'external_authority'):
                self.assertIs(result[flag], False)

    def test_changes_on_either_read_fail_closed(self):
        self.read.side_effect = [self.receipt, dict(self.receipt, state='DISPATCH_ONLY')]
        with self.assertRaises(PermissionError):
            self.inspect()
        self.read.side_effect = None
        self.store.inspect_recovery_ticket.side_effect = [self.row, dict(self.row, state='INTERRUPTED')]
        with self.assertRaises(PermissionError):
            self.inspect()

    def test_review_requires_binding(self):
        self.row['state'] = 'REVIEWED'
        self.receipt['state'] = 'DISPATCH_ONLY'
        with self.assertRaises(PermissionError):
            self.inspect()
        self.receipt['state'] = 'BINDING_RECORDED'
        self.assertEqual(self.inspect()['ledger_state'], 'REVIEWED')

    def test_halt_and_fixture_denied(self):
        for halted in (False, None, 1):
            with self.assertRaises(PermissionError):
                self.inspect(halted)
        self.read.assert_not_called()
        self.row['model_sha256'] = FIXTURE_MODEL_SHA256
        with self.assertRaises(ValueError):
            self.inspect()

    def test_inconsistent_identity_denied(self):
        self.row['attempt'] = True
        with self.assertRaises(PermissionError):
            self.inspect()
        self.row['attempt'] = 1
        self.receipt['request_sha256'] = 'f'*64
        with self.assertRaises(PermissionError):
            self.inspect()
