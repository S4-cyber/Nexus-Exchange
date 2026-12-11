from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from nexus_exchange.sam_registration_binding import BoundRegistrationBudget, request_binding
from nexus_exchange.sam_registration_seal import SealedRegistrationBudget

NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)
TASK = 'a' * 32
KEY = b'k' * 32
PERMIT = dict(approved=True, quota_confirmed=True, halt_check=lambda: False)


class SealTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        initializer = patch('nexus_exchange.sam_registration_seal.RegistrationKeyVault.initialize', side_effect=self.create_key)
        initializer.start()
        self.addCleanup(initializer.stop)
        loader = patch('nexus_exchange.sam_registration_seal.RegistrationKeyVault.load', return_value=KEY)
        self.load = loader.start()
        self.addCleanup(loader.stop)
        self.budget = SealedRegistrationBudget(self.folder)
        self.scope = dict(task=TASK, binding=request_binding(KEY, 'ZZZZ12345678', 'synthetic-key-123'))

    def create_key(self, *, approved):
        if approved is not True:
            raise PermissionError
        with (self.folder / 'sam-registration-binding.dpapi').open('xb'):
            pass

    def reserve(self, now=NOW):
        return self.budget.reserve(now, **self.scope, **PERMIT)

    def change(self, sql):
        with closing(sqlite3.connect(self.budget.path)) as db, db:
            db.execute(sql)

    def test_explicit_provision_and_restart(self):
        with self.assertRaises(PermissionError):
            self.budget.initialize()
        self.assertFalse(self.budget.path.exists())
        self.budget.initialize(approved=True)
        token = self.reserve()
        self.budget = SealedRegistrationBudget(self.folder)
        self.budget.claim(token, NOW, **self.scope, **PERMIT)
        self.budget.finish(token, NOW, 'FAILED', **self.scope)
        self.reserve(NOW + timedelta(minutes=1))
        with self.assertRaises(FileExistsError):
            self.budget.initialize(approved=True)

    def test_wrong_key_blocks_without_resealing(self):
        self.budget.initialize(approved=True)
        before = self.budget.path.read_bytes()
        self.load.return_value = b'x' * 32
        with self.assertRaisesRegex(ValueError, 'SAM_SEAL_MISMATCH'):
            self.reserve()
        self.assertEqual(before, self.budget.path.read_bytes())
        self.load.return_value = KEY
        self.reserve()

    def test_semantically_valid_history_edit_blocks(self):
        self.budget.initialize(approved=True)
        token = self.reserve()
        self.budget.finish(token, NOW, 'FAILED', **self.scope)
        self.change("UPDATE reservations SET outcome='INTERRUPTED'")
        with self.assertRaisesRegex(ValueError, 'SAM_SEAL_MISMATCH'):
            self.reserve(NOW + timedelta(minutes=1))

    def test_truncation_blocks(self):
        self.budget.initialize(approved=True)
        self.reserve()
        self.change('DELETE FROM reservations')
        with self.assertRaisesRegex(ValueError, 'SAM_SEAL_MISMATCH'):
            self.reserve()

    def test_missing_seal_blocks(self):
        self.budget.initialize(approved=True)
        self.change('DELETE FROM ledger_seal')
        with self.assertRaises(ValueError):
            self.reserve()

    def test_missing_key_never_creates_ledger(self):
        self.load.side_effect = FileNotFoundError
        with self.assertRaises(FileNotFoundError):
            self.budget.initialize(approved=True)
        self.assertFalse(self.budget.path.exists())

    def test_legacy_ledger_never_promoted(self):
        BoundRegistrationBudget(self.budget.path).initialize()
        before = self.budget.path.read_bytes()
        with self.assertRaises(ValueError):
            self.reserve()
        with self.assertRaises(FileExistsError):
            self.budget.initialize(approved=True)
        self.assertEqual(before, self.budget.path.read_bytes())

    def test_failed_transaction_preserves_seal(self):
        self.budget.initialize(approved=True)
        token = self.reserve()
        before = self.budget.path.read_bytes()
        with self.assertRaises(PermissionError):
            self.budget.claim(token, NOW, task='b'*32, binding=self.scope['binding'], **PERMIT)
        self.assertEqual(before, self.budget.path.read_bytes())
        self.budget.claim(token, NOW, **self.scope, **PERMIT)

    def test_missing_ledger_cannot_reprovision_with_existing_key(self):
        self.budget.initialize(approved=True)
        self.budget.path.unlink()
        with self.assertRaises(FileExistsError):
            self.budget.initialize(approved=True)
        self.assertFalse(self.budget.path.exists())

    def test_key_not_retained_in_database(self):
        self.budget.initialize(approved=True)
        self.reserve()
        self.assertNotIn(KEY, self.budget.path.read_bytes())


if __name__ == '__main__':
    unittest.main()
