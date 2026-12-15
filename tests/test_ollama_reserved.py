import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import Mock, patch
from nexus_exchange.ollama_reserved import prepare_reserved_generate

NOW = datetime(2026, 12, 7, tzinfo=timezone.utc)
PLAN, MODEL, REQUEST, RESERVATION, SNAPSHOT = (c*64 for c in 'abcde')


class ReservedBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.store = Mock()
        self.ticket = dict(plan_id=PLAN, attempt=1, reservation_id=RESERVATION,
                           request_sha256=REQUEST)
        self.original = dict(plan_id=PLAN, snapshot_sha256=SNAPSHOT)
        self.current = dict(self.original)
        self.row = dict(self.ticket, state='RESERVED', model_sha256=MODEL,
                        snapshot_sha256=SNAPSHOT, reserved_at=NOW.isoformat())
        self.store.status.return_value = dict(state='RESERVED', attempts=[self.row])
        self.request = dict(request_sha256=REQUEST, model_sha256=MODEL,
                            snapshot_sha256=SNAPSHOT, attempt=1)
        self.addCleanup(patch.stopall)
        self.permit = patch('nexus_exchange.ollama_reserved._permit').start()
        self.validate = patch('nexus_exchange.ollama_reserved.validate_snapshot', side_effect=lambda x:x).start()
        self.compare = patch('nexus_exchange.ollama_reserved._compare_scope').start()
        self.prepare = patch('nexus_exchange.ollama_reserved.prepare_generate', return_value=(self.request, b'body')).start()
        self.match = patch('nexus_exchange.ollama_reserved.match_history_pins', return_value=None).start()

    def run_prepare(self, **kw):
        opts = dict(now=NOW, approved=True, halted=False)
        return prepare_reserved_generate(self.store, self.ticket, self.original, self.current,
                                         'qwen3:4b', MODEL, **dict(opts, **kw))

    def test_bound_and_read_only(self):
        self.assertEqual(self.run_prepare(), (self.request, b'body'))
        self.store.status.assert_called_once_with(PLAN, halted=False)
        self.prepare.assert_called_once_with(self.original, 'qwen3:4b', MODEL, 1,
                                             now=NOW, approved=True, halted=False, history_pin=None)
        self.assertEqual(len(self.store.mock_calls), 1)

    def test_stale_or_mismatched_ticket_never_prepares(self):
        for k, v in [('attempt', True), ('request_sha256', 'f'*64), ('reservation_id', 'f'*64)]:
            old = self.ticket[k]
            self.ticket[k] = v
            with self.subTest(k=k), self.assertRaises(ValueError):
                self.run_prepare()
            self.ticket[k] = old
        self.store.status.return_value['state'] = 'FAILED'
        with self.assertRaises(ValueError):
            self.run_prepare()
        self.prepare.assert_not_called()

    def test_drift_and_permission_rejection(self):
        self.compare.side_effect = ValueError('scope drift')
        with self.assertRaises(ValueError):
            self.run_prepare()
        self.prepare.assert_not_called()
        self.permit.side_effect = PermissionError('halt')
        with self.assertRaises(PermissionError):
            self.run_prepare()

    def test_rebuilt_request_must_match_reserved_digest(self):
        self.request['request_sha256'] = 'f'*64
        with self.assertRaises(ValueError):
            self.run_prepare()


if __name__ == '__main__':
    unittest.main()
