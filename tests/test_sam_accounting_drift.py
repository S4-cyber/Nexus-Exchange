from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock
import os

from nexus_exchange.sam_accounting_oversight import inspect_accounting, permits_offline_resume

NOW = datetime(2026, 12, 6, tzinfo=timezone.utc)


class AccountingDriftTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.key = self.root / 'key.dpapi'
        self.budget = Mock()
        self.budget.path = self.root / 'ledger.sqlite3'
        self.key.write_bytes(b'owned key fixture')
        self.budget.path.write_bytes(b'owned ledger fixture')
        self.closed = dict(open_state='NONE', external_authority=False)
        self.budget.inspect.return_value = self.closed

    def inspect(self):
        return inspect_accounting(self.budget, self.key, now=NOW)

    def assert_hold(self, result):
        self.assertEqual(result, dict(state='REVIEW_REQUIRED', accounting=None,
                                     external_authority=False, dispatch_enabled=False))
        self.assertFalse(permits_offline_resume(result))

    def test_stable_pair_preserves_existing_behavior(self):
        self.assertTrue(permits_offline_resume(self.inspect()))
        self.budget.inspect.assert_called_once_with(NOW)

    def test_pair_member_disappears_during_inspection(self):
        for path in (self.key, self.budget.path):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                def inspect(_):
                    path.unlink()
                    return self.closed
                self.budget.inspect.side_effect = inspect
                self.assert_hold(self.inspect())
                self.assertFalse(path.exists())
                path.write_bytes(original)

    def test_key_replacement_during_inspection(self):
        replacement = self.root / 'replacement'
        replacement.write_bytes(b'other owned key fixture')
        def inspect(_):
            os.replace(replacement, self.key)
            return self.closed
        self.budget.inspect.side_effect = inspect
        self.assert_hold(self.inspect())
        self.assertEqual(self.key.read_bytes(), b'other owned key fixture')

    def test_ledger_changes_during_inspection(self):
        def inspect(_):
            self.budget.path.write_bytes(b'changed ledger fixture, longer')
            return self.closed
        self.budget.inspect.side_effect = inspect
        self.assert_hold(self.inspect())

    def test_sidecar_appears_during_inspection(self):
        for suffix in ('-journal', '-wal', '-shm'):
            with self.subTest(suffix=suffix):
                sidecar = Path(str(self.budget.path) + suffix)
                def inspect(_):
                    sidecar.touch()
                    return self.closed
                self.budget.inspect.side_effect = inspect
                self.assert_hold(self.inspect())
                self.assertTrue(sidecar.exists())
                sidecar.unlink()

    def test_nonregular_pair_member_is_not_opened(self):
        self.key.unlink()
        self.key.mkdir()
        self.assert_hold(self.inspect())
        self.budget.inspect.assert_not_called()

    def test_hardlinked_pair_member_is_not_opened(self):
        alias = self.root / 'alias'
        try:
            os.link(self.key, alias)
        except OSError as exc:
            self.skipTest(f'hard links unavailable: {type(exc).__name__}')
        self.assert_hold(self.inspect())
        self.budget.inspect.assert_not_called()
