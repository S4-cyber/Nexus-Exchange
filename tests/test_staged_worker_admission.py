import unittest
from unittest.mock import Mock, patch

from nexus_exchange.ollama_staged_admission import consume_staged_worker_admission


class StagedWorkerAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.ticket = dict(plan_id='a'*64, reservation_id='b'*64,
                           request_sha256='c'*64, attempt=1)
        self.pin = 'd'*64
        self.db = object()
        self.store = Mock()
        self.halt = Mock(return_value=False)
        self.events = []
        self.open = self.boundary('open_staged_generate', b'body')
        self.claim = self.boundary('claim_worker_binding', None)
        self.check = self.boundary('require_active_worker_binding', None)
        self.store.require_reserved_ticket.side_effect = lambda ticket: self.events.append('ledger')

    def boundary(self, name, value):
        p = patch('nexus_exchange.ollama_staged_admission.' + name)
        m = p.start()
        self.addCleanup(p.stop)
        def call(*args, **kwargs):
            self.events.append(name)
            return value
        m.side_effect = call
        return m

    def consume(self, approved=True):
        return consume_staged_worker_admission(self.db, self.store, self.ticket,
            b'frame', self.pin, approved=approved, halt_check=self.halt)

    def test_exact_order_and_no_returned_authority(self):
        self.assertIsNone(self.consume())
        self.assertEqual(self.events, ['open_staged_generate', 'ledger',
            'claim_worker_binding', 'require_active_worker_binding', 'ledger',
            'require_active_worker_binding'])
        self.claim.assert_called_once_with(self.db, self.ticket, self.pin,
            approved=True, halted=False)
        self.assertEqual(self.halt.call_count, 4)

    def test_no_consent_or_unknown_halt_never_consumes(self):
        for value in (None, False, 1):
            with self.assertRaises(PermissionError):
                self.consume(value)
        self.halt.return_value = 0
        with self.assertRaises(PermissionError):
            self.consume()
        self.claim.assert_not_called()

    def test_invalid_frame_or_ledger_never_consumes(self):
        self.open.side_effect = ValueError('invalid frame')
        with self.assertRaises(ValueError):
            self.consume()
        self.open.side_effect = None
        self.store.require_reserved_ticket.side_effect = PermissionError('ledger')
        with self.assertRaises(PermissionError):
            self.consume()
        self.claim.assert_not_called()

    def test_halt_before_commit_never_consumes(self):
        self.halt.side_effect = [False, True]
        with self.assertRaises(PermissionError):
            self.consume()
        self.claim.assert_not_called()

    def test_post_commit_halt_or_drift_never_retries(self):
        self.halt.side_effect = [False, False, True]
        with self.assertRaises(PermissionError):
            self.consume()
        self.claim.assert_called_once()
        self.claim.reset_mock()
        self.halt.side_effect = None
        self.halt.return_value = False
        self.check.side_effect = [None, PermissionError('binding changed')]
        with self.assertRaises(PermissionError):
            self.consume()
        self.claim.assert_called_once()

    def test_failed_claim_stops_without_retry(self):
        self.claim.side_effect = PermissionError('already consumed')
        with self.assertRaises(PermissionError):
            self.consume()
        self.claim.assert_called_once()
        self.check.assert_not_called()

    def test_ticket_pinned_before_callbacks(self):
        original = dict(self.ticket)
        def mutate():
            self.ticket['attempt'] = 3
            return False
        self.halt.side_effect = mutate
        self.consume()
        self.claim.assert_called_once_with(self.db, original, self.pin,
            approved=True, halted=False)
