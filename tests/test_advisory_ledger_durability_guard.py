"""Owned SQLite fixtures for the advisory write durability boundary."""
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from nexus_exchange.advisory_storage_guard import require_ledger_durability


class LedgerDurabilityGuardTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = sqlite3.connect(Path(temp.name) / 'ledger.sqlite3', isolation_level=None)
        self.addCleanup(self.db.close)
        self.db.execute('PRAGMA main.synchronous=FULL')
        self.db.execute('CREATE TABLE fixture(value TEXT)')

    def test_persistent_journals_and_full_or_extra_are_accepted(self):
        for mode in ('DELETE', 'TRUNCATE', 'PERSIST', 'WAL'):
            self.assertEqual(self.db.execute('PRAGMA main.journal_mode=' + mode).fetchone()[0], mode.lower())
            for sync in ('FULL', 'EXTRA'):
                with self.subTest(mode=mode, sync=sync):
                    self.db.execute('PRAGMA main.synchronous=' + sync)
                    require_ledger_durability(self.db)

    def test_volatile_disk_journals_are_denied(self):
        for mode in ('MEMORY', 'OFF'):
            with self.subTest(mode=mode):
                self.assertEqual(self.db.execute('PRAGMA main.journal_mode=' + mode).fetchone()[0], mode.lower())
                with self.assertRaisesRegex(PermissionError, 'unsafe advisory ledger durability'):
                    require_ledger_durability(self.db)
                self.assertFalse(self.db.in_transaction)

    def test_weakened_sync_is_denied_even_with_persistent_journal(self):
        for sync in ('OFF', 'NORMAL'):
            with self.subTest(sync=sync):
                self.db.execute('PRAGMA main.synchronous=' + sync)
                with self.assertRaisesRegex(PermissionError, 'unsafe advisory ledger durability'):
                    require_ledger_durability(self.db)

    def test_pathless_memory_fixture_is_not_disk_durability(self):
        db = sqlite3.connect(':memory:', isolation_level=None)
        self.addCleanup(db.close)
        db.execute('PRAGMA main.synchronous=FULL')
        require_ledger_durability(db)
        db.execute('PRAGMA main.journal_mode=OFF')
        with self.assertRaises(PermissionError):
            require_ledger_durability(db)

    def test_guard_preserves_owner_transaction_and_does_not_decode_paths(self):
        seen = []
        self.db.text_factory = lambda raw: seen.append(raw) or raw.decode()
        self.db.execute('BEGIN IMMEDIATE')
        try:
            require_ledger_durability(self.db)
            self.assertTrue(self.db.in_transaction)
            self.assertEqual(seen, [])
        finally:
            self.db.execute('ROLLBACK')
