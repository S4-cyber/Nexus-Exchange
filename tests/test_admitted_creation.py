import unittest
from unittest.mock import Mock, patch

from nexus_exchange import ollama_staged_admission as admission


class AdmittedCreationTests(unittest.TestCase):
    def setUp(self):
        self.db = object()
        self.store = Mock()
        self.ticket = dict(plan_id='a'*64, reservation_id='b'*64,
                           request_sha256='c'*64, attempt=1)
        self.pin = 'd'*64
        self.halt = Mock(return_value=False)
        self.create = Mock()
        self.addCleanup(patch.stopall)
        self.consume = patch.object(admission, 'consume_staged_worker_admission').start()
        self.check = patch.object(admission, 'require_active_worker_binding').start()

    def invoke(self, **changes):
        opts = dict(approved=True, halt_check=self.halt, create_suspended=self.create)
        return admission._create_admitted_staged_worker(self.db, self.store,
            self.ticket, b'frame', self.pin, **dict(opts, **changes))

    def test_creation_after_consume_then_postcheck(self):
        order = []
        self.consume.side_effect = lambda *a, **k: order.append('consume')
        self.create.side_effect = lambda: order.append('create')
        self.check.side_effect = lambda *a: order.append('binding')
        self.store.require_reserved_ticket.side_effect = lambda *a: order.append('ledger')
        self.assertIsNone(self.invoke())
        self.assertEqual(order, ['consume', 'create', 'binding', 'ledger', 'binding'])
        self.create.assert_called_once_with()

    def test_failed_consumption_never_creates(self):
        self.consume.side_effect = PermissionError('consumed')
        with self.assertRaises(PermissionError):
            self.invoke()
        self.create.assert_not_called()

    def test_ambiguous_creation_never_retries(self):
        self.create.side_effect = OSError('uncertain')
        with self.assertRaises(OSError):
            self.invoke()
        self.create.assert_called_once_with()
        self.check.assert_not_called()

    def test_post_creation_halt_or_drift_denies(self):
        self.halt.side_effect = [False, True]
        with self.assertRaises(PermissionError):
            self.invoke()
        self.create.assert_called_once()
        self.check.assert_not_called()
        self.halt.side_effect = None
        self.halt.return_value = False
        self.check.side_effect = [None, PermissionError('drift')]
        with self.assertRaises(PermissionError):
            self.invoke()
        self.assertEqual(self.create.call_count, 2)

    def test_unknown_consent_or_invalid_callback_denies(self):
        for value in (None, False, 1):
            with self.assertRaises(PermissionError):
                self.invoke(approved=value)
        with self.assertRaises(TypeError):
            self.invoke(create_suspended=None)
        self.consume.assert_not_called()
        self.create.assert_not_called()

    def test_pins_original_ticket_across_creation(self):
        original = dict(self.ticket)
        self.create.side_effect = lambda: self.ticket.update(attempt=3)
        self.invoke()
        self.check.assert_called_with(self.db, original, self.pin)
        self.store.require_reserved_ticket.assert_called_once_with(original)

    def test_halt_after_consume_never_creates(self):
        self.halt.return_value = None
        with self.assertRaises(PermissionError):
            self.invoke()
        self.consume.assert_called_once()
        self.create.assert_not_called()
