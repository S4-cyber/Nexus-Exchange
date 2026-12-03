import sqlite3
import tempfile
import unittest
from pathlib import Path

from nexus_exchange.operator_history_read import open_history


class FinanceHistoryBoundaryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'finance # %.sqlite3'

    def seed(self, schema):
        db = sqlite3.connect(self.path)
        try:
            db.executescript(schema)
        finally:
            db.close()

    def test_both_finance_tables_are_read_only(self):
        for primary, child in (('sim_invoices_v1', 'sim_receipts_v1'),
                               ('csv_obligations_v1', 'csv_obligation_notes_v1')):
            with self.subTest(primary=primary):
                self.seed(f'CREATE TABLE {primary}(value TEXT); CREATE TABLE {child}(value TEXT); '
                          f"INSERT INTO {primary} VALUES ('held'); INSERT INTO {child} VALUES ('held');")
                before = self.path.read_bytes()
                db = open_history(self.path, table=primary)
                try:
                    self.assertEqual(db.execute('PRAGMA query_only').fetchone(), (1,))
                    db.execute('PRAGMA query_only=OFF')
                    for name in (primary, child):
                        self.assertEqual(db.execute(f'SELECT value FROM main.{name}').fetchall(), [('held',)])
                        with self.assertRaises(sqlite3.OperationalError):
                            db.execute(f'DELETE FROM main.{name}')
                finally:
                    db.close()
                self.assertEqual(self.path.read_bytes(), before)

    def test_missing_or_view_child_fails_without_repair(self):
        self.seed('CREATE TABLE sim_invoices_v1(value TEXT); '
                  'CREATE TABLE csv_obligations_v1(value TEXT); '
                  'CREATE VIEW csv_obligation_notes_v1 AS SELECT * FROM csv_obligations_v1;')
        before = self.path.read_bytes()
        for table in ('sim_invoices_v1', 'csv_obligations_v1'):
            with self.subTest(table=table), self.assertRaises(ValueError):
                open_history(self.path, table=table)
        self.assertEqual(self.path.read_bytes(), before)

    def test_missing_file_and_unpaired_entry_point_denied(self):
        with self.assertRaises(ValueError):
            open_history(self.path, table='sim_invoices_v1')
        self.assertFalse(self.path.exists())
        self.seed('CREATE TABLE sim_receipts_v1(value TEXT);')
        with self.assertRaises(ValueError):
            open_history(self.path, table='sim_receipts_v1')
