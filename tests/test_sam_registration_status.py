from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from nexus_exchange.sam_registration_binding import request_binding
from nexus_exchange.sam_registration_key import RegistrationKeyVault
from nexus_exchange.sam_registration_seal import SealedRegistrationBudget

NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)
PERMIT = dict(approved=True, quota_confirmed=True, halt_check=lambda: False)


def scope(directory):
    key = RegistrationKeyVault(directory).load()
    return dict(task='a' * 32, binding=request_binding(key, 'ZZZZ12345678', 'synthetic-key-123'))


def exercise_lifecycle(test, directory):
    budget = SealedRegistrationBudget(directory)
    budget.initialize(approved=True)
    empty = budget.inspect(NOW)
    test.assertEqual(empty['reservation_count'], 0)
    test.assertEqual(empty['open_state'], 'NONE')
    test.assertIs(empty['external_authority'], False)
    request = scope(directory)
    token = budget.reserve(NOW, **request, **PERMIT)
    budget = SealedRegistrationBudget(directory)
    test.assertEqual(budget.inspect(NOW)['open_state'], 'RESERVED')
    budget.claim(token, NOW, **request, **PERMIT)
    test.assertEqual(budget.inspect(NOW)['open_state'], 'CLAIMED')
    budget.finish(token, NOW, 'FAILED', **request)
    status = budget.inspect(NOW)
    test.assertEqual(status['cooldown_seconds'], 60)
    test.assertEqual(status['rolling_24h_count'], 1)
    test.assertEqual(status['remaining_history_capacity'], 4095)
    test.assertEqual(status['open_state'], 'NONE')
    test.assertNotIn(token, repr(status))
    test.assertNotIn(request['task'], repr(status))
    test.assertNotIn(request['binding'], repr(status))
    test.assertEqual(budget.inspect(NOW + timedelta(days=1))['rolling_24h_count'], 0)


class StatusTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        # Reversible synthetic fixture; not cryptographic protection.
        protector = patch('nexus_exchange.sam_registration_key._crypt',
                          side_effect=lambda data, encrypt: data[::-1])
        protector.start()
        self.addCleanup(protector.stop)
        self.budget = SealedRegistrationBudget(self.directory)

    def test_combined_fixture_lifecycle(self):
        exercise_lifecycle(self, self.directory)

    def test_inspection_preserves_database_bytes_and_mtime(self):
        self.budget.initialize(approved=True)
        self.budget.reserve(NOW, **scope(self.directory), **PERMIT)
        before = self.budget.path.read_bytes(), self.budget.path.stat().st_mtime_ns
        for offset in (0, 31, 86400):
            status = self.budget.inspect(NOW + timedelta(seconds=offset))
            self.assertEqual(status['open_state'], 'RESERVED')
            self.assertIsNone(status['cooldown_seconds'])
        self.assertEqual(before, (self.budget.path.read_bytes(), self.budget.path.stat().st_mtime_ns))

    def test_future_history_rejected(self):
        self.budget.initialize(approved=True)
        request = scope(self.directory)
        token = self.budget.reserve(NOW, **request, **PERMIT)
        self.budget.claim(token, NOW + timedelta(seconds=5), **request, **PERMIT)
        with self.assertRaisesRegex(ValueError, 'SAM_SEAL_CLOCK_BEFORE_HISTORY'):
            self.budget.inspect(NOW)
        self.budget.finish(token, NOW + timedelta(seconds=10), 'FAILED', **request)
        with self.assertRaisesRegex(ValueError, 'SAM_SEAL_CLOCK_BEFORE_HISTORY'):
            self.budget.inspect(NOW + timedelta(seconds=5))

    def test_tampered_history_not_projected_or_resealed(self):
        self.budget.initialize(approved=True)
        self.budget.reserve(NOW, **scope(self.directory), **PERMIT)
        with closing(sqlite3.connect(self.budget.path)) as db, db:
            db.execute('DELETE FROM reservations')
        before = self.budget.path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'SAM_SEAL_MISMATCH'):
            self.budget.inspect(NOW)
        self.assertEqual(before, self.budget.path.read_bytes())

    def test_missing_pair_not_created_by_inspection(self):
        with self.assertRaises(FileNotFoundError):
            self.budget.inspect(NOW)
        self.assertEqual(list(self.directory.iterdir()), [])
        self.budget.initialize(approved=True)
        self.budget.path.unlink()
        with self.assertRaises(FileNotFoundError):
            self.budget.inspect(NOW)
        self.assertFalse(self.budget.path.exists())

    def test_concurrent_reservations_remain_single_and_authenticated(self):
        self.budget.initialize(approved=True)
        request = scope(self.directory)
        def attempt(_):
            try:
                SealedRegistrationBudget(self.directory).reserve(NOW, **request, **PERMIT)
                return True
            except PermissionError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(attempt, range(2))), 1)
        self.assertEqual(self.budget.inspect(NOW)['reservation_count'], 1)


@unittest.skipUnless(os.name == 'nt', 'native Windows DPAPI required')
class NativeStatusTests(unittest.TestCase):
    def test_native_dpapi_and_authenticated_ledger_lifecycle(self):
        with TemporaryDirectory() as directory:
            exercise_lifecycle(self, directory)


if __name__ == '__main__':
    unittest.main()
