import json
import unittest
from unittest.mock import Mock, patch

from nexus_exchange.ollama_ledger import complete_captured_current
from nexus_exchange.advisory_fixture_transcript import FIXTURE_MODEL_SHA256

MODEL = 'a' * 64


def inventory(pin=MODEL):
    return json.dumps({'models': [{'name': 'qwen3:4b', 'model': 'qwen3:4b',
                                    'digest': pin}]}).encode('utf-8')


def envelope(inner=b'{}'):
    return json.dumps(dict(model='qwen3:4b', done=True, done_reason='stop',
                           response=inner.decode('ascii'))).encode('utf-8')


class CapturedLedgerBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.store = Mock()
        self.ticket, self.request = {}, {'model_sha256': MODEL}
        self.original, self.current = {}, {}
        self.opts = dict(expected_model='qwen3:4b', expected_model_sha256=MODEL,
                         inventory_before=inventory(), inventory_after=inventory(),
                         now=None, approved=True, halted=False, worker_drained=True)

    def complete(self, **changes):
        opts = dict(self.opts, **changes)
        return complete_captured_current(self.store, self.ticket, self.request,
                                         self.original, self.current, envelope(), **opts)

    def test_delegates_exact_inner_and_both_history_pins(self):
        with patch('nexus_exchange.ollama_ledger._permit') as permit:
            result = self.complete(history_pin='original', current_history_pin='fresh')
        permit.assert_called_once_with(True, False)
        self.store.complete_current.assert_called_once_with(
            self.ticket, self.request, self.original, self.current, b'{}',
            now=None, approved=True, halted=False, worker_drained=True,
            history_pin='original', current_history_pin='fresh')
        self.assertIs(result, self.store.complete_current.return_value)

    def test_denies_without_drain_or_consent_before_delegate(self):
        with patch('nexus_exchange.ollama_ledger._permit') as permit:
            for drain in (None, False, 1):
                with self.subTest(drain=drain), self.assertRaises(PermissionError):
                    self.complete(worker_drained=drain)
            permit.side_effect = PermissionError('denied')
            with self.assertRaises(PermissionError):
                self.complete()
        self.store.complete_current.assert_not_called()

    def test_rejects_inventory_and_fixture_pin_before_delegate(self):
        with patch('nexus_exchange.ollama_ledger._permit'):
            for opts in (dict(inventory_before=inventory('b'*64)),
                         dict(inventory_after=b'{}'), dict(expected_model='qwen3:14b')):
                with self.subTest(opts=opts), self.assertRaises(ValueError):
                    self.complete(**opts)
            self.request['model_sha256'] = FIXTURE_MODEL_SHA256
            with self.assertRaises(ValueError):
                self.complete(expected_model_sha256=FIXTURE_MODEL_SHA256,
                              inventory_before=inventory(FIXTURE_MODEL_SHA256),
                              inventory_after=inventory(FIXTURE_MODEL_SHA256))
        self.store.complete_current.assert_not_called()

    def test_delegate_rejection_propagates_without_retry(self):
        self.store.complete_current.side_effect = ValueError('scope drift')
        with patch('nexus_exchange.ollama_ledger._permit'), self.assertRaisesRegex(ValueError, 'scope drift'):
            self.complete()
        self.assertEqual(self.store.complete_current.call_count, 1)
