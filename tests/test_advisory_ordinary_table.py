"""Real SQLite fixtures: a ledger must be an ordinary b-tree table."""
import sqlite3
import unittest

from nexus_exchange.advisory_storage_guard import require_ledger_table


class AdvisoryOrdinaryTableTests(unittest.TestCase):
    def connect(self):
        db = sqlite3.connect(':memory:', isolation_level=None)
        self.addCleanup(db.close)
        return db

    def test_virtual_table_is_not_an_advisory_ledger(self):
        db = self.connect()
        try:
            db.execute('CREATE VIRTUAL TABLE advisory_attempts_v1 USING fts5(plan_id, payload, digest)')
        except sqlite3.OperationalError as exc:
            if 'no such module' not in str(exc):
                raise
            self.skipTest('SQLite FTS5 fixture module unavailable')
        db.execute('BEGIN')
        for write in (False, True):
            with self.subTest(write=write), self.assertRaisesRegex(ValueError, 'schema missing'):
                require_ledger_table(db, reject_triggers=write)
        self.assertTrue(db.in_transaction)
        db.execute('ROLLBACK')
        self.assertEqual(db.execute('SELECT count(*) FROM advisory_attempts_v1').fetchone(), (0,))

    def test_ordinary_rowid_and_without_rowid_tables_are_allowed(self):
        for suffix in ('', ' WITHOUT ROWID'):
            with self.subTest(suffix=suffix):
                db = self.connect()
                db.execute('CREATE TABLE advisory_attempts_v1(plan_id TEXT PRIMARY KEY, payload TEXT, digest TEXT)' + suffix)
                db.execute('BEGIN IMMEDIATE')
                require_ledger_table(db, reject_triggers=True)
                self.assertTrue(db.in_transaction)
                db.execute('ROLLBACK')
