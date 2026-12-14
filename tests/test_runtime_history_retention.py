"""Owner-bound retention admission, using a mocked protected vault."""
import unittest
from pathlib import Path
from threading import Lock, current_thread
from unittest.mock import Mock, patch

from nexus_exchange.runtime_guard import RuntimeGuard


class RuntimeHistoryRetentionTests(unittest.TestCase):
    def setUp(self):
        self.guard = object.__new__(RuntimeGuard)
        self.guard._directory = Path('owned-fixture-directory')
        self.guard._require_idle = Mock()
        # These isolated facade tests bypass __init__; initialize every
        # reservation field used by the real Governor methods.
        self.guard._halt_lock = Lock()
        self.guard._halt_generation = 0
        self.guard._closed = False
        self.guard._owner_thread = current_thread()
        self.guard._lock = Mock(closed=False)
        self.guard._council_active = False
        self.guard._operator_active = False
        self.guard._browser_active = False
        self.guard._advisory_active = False
        self.guard.events = Mock()
        self.guard.events.read.return_value = []
        self.guard._faulted = False
        self.guard.is_set = Mock(return_value=False)
        self.guard.status = Mock(return_value={'state': 'offline_ready',
                                               'advisory_cleanup_unconfirmed': False})
        self.guard._council_pending = Mock(return_value=0)
        self.guard._advisory_pending = Mock(return_value=0)
        self.vault = patch('nexus_exchange.usaspending_history_vault.TransactionHistory').start()
        self.addCleanup(patch.stopall)
        self.scope = dict(award_id='CONT_AWD_FIXTURE', before='2026-12-06T00:00:00+00:00')

    def test_exact_confirmation_before_vault_access(self):
        for value in (None, False, 1, 'true'):
            with self.assertRaises(PermissionError):
                self.guard.preview_transaction_retention(**self.scope, confirmed=value)
            with self.assertRaises(PermissionError):
                self.guard.apply_transaction_retention(**self.scope,
                    expected_plan_sha256='a' * 64, confirmed=value)
        self.vault.assert_not_called()

    def test_scope_and_trusted_permit_forwarded(self):
        result = self.guard.preview_transaction_retention(**self.scope, confirmed=True)
        preview_permit = self.vault.call_args.kwargs['permit']
        self.vault.assert_called_once_with(self.guard._directory, permit=preview_permit)
        self.assertTrue(callable(preview_permit))
        self.assertFalse(self.guard._operator_active)
        with self.assertRaises(PermissionError):
            preview_permit()
        self.vault.return_value.preview_retention.assert_called_once_with(**self.scope)
        self.assertIs(result, self.vault.return_value.preview_retention.return_value)
        self.vault.return_value.apply_retention.assert_not_called()
        result = self.guard.apply_transaction_retention(**self.scope,
            expected_plan_sha256='a' * 64, confirmed=True)
        self.vault.return_value.apply_retention.assert_called_once_with(**self.scope,
            expected_plan_sha256='a' * 64, confirmed=True)
        self.assertIs(result, self.vault.return_value.apply_retention.return_value)
        self.assertFalse(self.guard._operator_active)
        with self.assertRaises(PermissionError):
            self.vault.call_args.kwargs['permit']()
        self.guard.is_set.return_value = True
        with self.assertRaises(PermissionError):
            self.vault.call_args.kwargs['permit']()

    def test_halt_fault_pending_and_owner_denials(self):
        for method in (self.guard.preview_transaction_retention,
                       self.guard.apply_transaction_retention):
            kwargs = dict(self.scope, confirmed=True)
            if method == self.guard.apply_transaction_retention:
                kwargs['expected_plan_sha256'] = 'a' * 64
            for attr, value, reset in [('is_set', True, False),
                                      ('_council_pending', 1, 0), ('_advisory_pending', 1, 0)]:
                target = getattr(self.guard, attr)
                target.return_value = value
                with self.subTest(attr=attr), self.assertRaises(PermissionError):
                    method(**kwargs)
                target.return_value = reset
            self.guard._faulted = True
            with self.assertRaises(PermissionError):
                method(**kwargs)
            self.guard._faulted = False
            self.guard.status.return_value['advisory_cleanup_unconfirmed'] = True
            with self.assertRaises(PermissionError):
                method(**kwargs)
            self.guard.status.return_value['advisory_cleanup_unconfirmed'] = False
            self.guard._require_idle.side_effect = PermissionError('owner unavailable')
            with self.assertRaises(PermissionError):
                method(**kwargs)
            self.guard._require_idle.side_effect = None
        self.vault.assert_not_called()

    def test_vault_drift_or_failure_propagates_without_retry(self):
        self.vault.return_value.apply_retention.side_effect = ValueError('retention preview no longer matches')
        with self.assertRaisesRegex(ValueError, 'preview no longer matches'):
            self.guard.apply_transaction_retention(**self.scope,
                expected_plan_sha256='a' * 64, confirmed=True)
        self.vault.return_value.apply_retention.assert_called_once()
