from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from nexus_exchange.sam_accounting_oversight import inspect_accounting

NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)


class OversightTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.key = self.root / 'key.dpapi'
        self.budget = Mock()
        self.budget.path = self.root / 'ledger.sqlite3'

    def inspect(self):
        result = inspect_accounting(self.budget, self.key, now=NOW)
        self.assertIs(result['external_authority'], False)
        self.assertIs(result['dispatch_enabled'], False)
        return result

    def test_absence_is_not_initialization_permission(self):
        self.assertEqual(self.inspect()['state'], 'ABSENT_OR_LOST')
        self.budget.inspect.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_partial_pair_and_sidecars_block(self):
        self.key.touch()
        self.assertEqual(self.inspect()['state'], 'REVIEW_REQUIRED')
        self.key.unlink()
        self.budget.path.touch()
        self.assertEqual(self.inspect()['state'], 'REVIEW_REQUIRED')
        self.key.touch()
        for suffix in ('-journal', '-wal', '-shm'):
            sidecar = Path(str(self.budget.path) + suffix)
            sidecar.touch()
            self.assertEqual(self.inspect()['state'], 'REVIEW_REQUIRED')
            sidecar.unlink()
        self.budget.inspect.assert_not_called()

    def test_complete_pair_delegates_to_authenticated_inspection(self):
        self.key.touch()
        self.budget.path.touch()
        self.budget.inspect.return_value = {'open_state': 'CLAIMED', 'external_authority': False}
        result = self.inspect()
        self.assertEqual(result['state'], 'AUTHENTICATED_LOCAL')
        self.assertEqual(result['accounting']['open_state'], 'CLAIMED')
        self.budget.inspect.assert_called_once_with(NOW)

    def test_expected_storage_failures_are_redacted(self):
        self.key.touch()
        self.budget.path.touch()
        for error in (ValueError('private path'), OSError('private path')):
            self.budget.inspect.side_effect = error
            result = self.inspect()
            self.assertEqual(result['state'], 'REVIEW_REQUIRED')
            self.assertIsNone(result['accounting'])
            self.assertNotIn('private path', repr(result))


class RuntimeOversightTests(TestCase):
    def test_owner_only_existing_accounting_while_halted(self):
        from concurrent.futures import ThreadPoolExecutor
        from nexus_exchange.runtime_guard import RuntimeGuard
        with TemporaryDirectory() as directory, RuntimeGuard(directory, clock=lambda: NOW) as guard:
            self.assertTrue(guard.is_set())
            result = guard.sam_accounting_status()
            self.assertEqual(result['state'], 'ABSENT_OR_LOST')
            self.assertIs(result['dispatch_enabled'], False)
            self.assertFalse((Path(directory) / 'sam-registration-budget.sqlite3').exists())
            with ThreadPoolExecutor(max_workers=1) as pool:
                with self.assertRaises(PermissionError):
                    pool.submit(guard.sam_accounting_status).result()
            guard._operator_active = True
            try:
                with self.assertRaises(PermissionError):
                    guard.sam_accounting_status()
            finally:
                guard._operator_active = False
            self.assertTrue(guard.is_set())

    def test_runtime_observes_existing_synthetic_pair_without_reset(self):
        from nexus_exchange.runtime_guard import RuntimeGuard
        from nexus_exchange.sam_registration_seal import SealedRegistrationBudget
        with TemporaryDirectory() as directory, RuntimeGuard(directory, clock=lambda: NOW) as guard:
            with patch('nexus_exchange.sam_registration_key._crypt', side_effect=lambda data, encrypt: data[::-1]):
                budget = SealedRegistrationBudget(directory)
                budget.initialize(approved=True)
                before = budget.path.read_bytes()
                result = guard.sam_accounting_status()
                self.assertEqual(result['state'], 'AUTHENTICATED_LOCAL')
                self.assertEqual(result['accounting']['reservation_count'], 0)
                self.assertEqual(before, budget.path.read_bytes())
                self.assertTrue(guard.is_set())
