"""Admission tests for the owner-only offline transaction history boundary."""
import unittest
from pathlib import Path
from threading import Lock, current_thread
from unittest.mock import Mock, patch

from nexus_exchange.runtime_guard import RuntimeGuard
from nexus_exchange.usaspending_history_vault import TransactionHistory


class RuntimeTransactionHistoryTests(unittest.TestCase):
    def setUp(self):
        self.runtime = object.__new__(RuntimeGuard)
        self.runtime._directory = Path('owned-fixture-directory')
        self.runtime._require_idle = Mock()
        # These isolated facade tests bypass __init__; initialize every
        # reservation field used by the real Governor methods.
        self.runtime._halt_lock = Lock()
        self.runtime._halt_generation = 0
        self.runtime._closed = False
        self.runtime._owner_thread = current_thread()
        self.runtime._lock = Mock(closed=False)
        self.runtime._council_active = False
        self.runtime._operator_active = False
        self.runtime._browser_active = False
        self.runtime._advisory_active = False
        self.runtime.events = Mock()
        self.runtime.events.read.return_value = []
        self.runtime._faulted = False
        self.runtime.is_set = Mock(return_value=False)
        self.runtime.status = Mock(return_value={'state': 'offline_ready',
                                                  'advisory_cleanup_unconfirmed': False})
        self.runtime._council_pending = Mock(return_value=0)
        self.runtime._advisory_pending = Mock(return_value=0)
        self.vault = patch('nexus_exchange.usaspending_history_vault.TransactionHistory').start()
        self.addCleanup(patch.stopall)

    def test_confirmed_read_and_record_are_scoped_to_owned_directory(self):
        result = self.runtime.read_transaction_history(award_id='fixture', confirmed=True)
        read_permit = self.vault.call_args.kwargs['permit']
        self.vault.assert_called_once_with(self.runtime._directory, permit=read_permit)
        self.assertTrue(callable(read_permit))
        self.assertFalse(self.runtime._operator_active)
        with self.assertRaises(PermissionError):
            read_permit()
        self.vault.return_value.read.assert_called_once_with(award_id='fixture')
        self.assertIs(result, self.vault.return_value.read.return_value)
        result = self.runtime.record_transaction_history([b'fixture'], award_id='fixture',
                                                         retrieved_at=None, confirmed=True)
        self.vault.return_value.record.assert_called_once_with([b'fixture'], award_id='fixture', retrieved_at=None)
        self.assertIs(result, self.vault.return_value.record.return_value)
        self.assertFalse(self.runtime._operator_active)
        with self.assertRaises(PermissionError):
            self.vault.call_args.kwargs['permit']()

    def test_exact_confirmation_required(self):
        for value in (None, False, 1, 'true'):
            with self.subTest(value=value), self.assertRaises(PermissionError):
                self.runtime.read_transaction_history(award_id='fixture', confirmed=value)
            with self.assertRaises(PermissionError):
                self.runtime.record_transaction_history([], award_id='fixture', retrieved_at=None, confirmed=value)
        self.vault.assert_not_called()

    def test_halt_fault_pending_and_idle_denials_before_vault(self):
        for attr, value in [('is_set', True), ('_council_pending', 1), ('_advisory_pending', 1)]:
            target = getattr(self.runtime, attr)
            target.return_value = value
            with self.subTest(attr=attr), self.assertRaises(PermissionError):
                self.runtime.read_transaction_history(award_id='fixture', confirmed=True)
            target.return_value = False if attr == 'is_set' else 0
        self.runtime._faulted = True
        with self.assertRaises(PermissionError):
            self.runtime.read_transaction_history(award_id='fixture', confirmed=True)
        self.runtime._faulted = False
        self.runtime.status.return_value['advisory_cleanup_unconfirmed'] = True
        with self.assertRaises(PermissionError):
            self.runtime.read_transaction_history(award_id='fixture', confirmed=True)
        self.runtime._require_idle.side_effect = PermissionError('owner unavailable')
        with self.assertRaises(PermissionError):
            self.runtime.read_transaction_history(award_id='fixture', confirmed=True)
        self.vault.assert_not_called()


class TransactionHistoryPermitTests(unittest.TestCase):
    def setUp(self):
        self.permit = Mock()
        self.vault = patch('nexus_exchange.usaspending_history_vault._HistoryVault').start()
        self.append = patch('nexus_exchange.usaspending_history_vault.append_observation').start()
        self.project = patch('nexus_exchange.usaspending_history_vault.history_for').start()
        self.addCleanup(patch.stopall)
        self.vault.return_value.load.return_value = None
        self.append.return_value = {'changed': True}

    def test_late_halt_prevents_write(self):
        self.permit.side_effect = [None, PermissionError('halted')]
        with self.assertRaises(PermissionError):
            TransactionHistory('fixture', permit=self.permit).record([], award_id='fixture', retrieved_at=None)
        self.vault.return_value.save.assert_not_called()

    def test_read_rechecks_after_load_and_before_return(self):
        self.permit.side_effect = [None, PermissionError('halted')]
        with self.assertRaises(PermissionError):
            TransactionHistory('fixture', permit=self.permit).read(award_id='fixture')
        self.project.assert_not_called()

    def test_success_and_idempotence(self):
        history = TransactionHistory('fixture', permit=self.permit)
        self.assertIs(history.record([], award_id='fixture', retrieved_at=None), self.project.return_value)
        self.vault.return_value.save.assert_called_once()
        self.vault.return_value.save.reset_mock()
        self.append.side_effect = lambda before, *args, **kwargs: before
        history.record([], award_id='fixture', retrieved_at=None)
        self.vault.return_value.save.assert_not_called()

    def test_invalid_callback_rejected(self):
        with self.assertRaises(ValueError):
            TransactionHistory('fixture', permit=True)
        self.vault.assert_not_called()
