import sqlite3
import tempfile
import unittest
from pathlib import Path

from nexus_exchange.operator_history_read import open_history


class ReadOnlyHistoryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'history # %.sqlite3'

    def seed(self, schema):
        db = sqlite3.connect(self.path)
        try:
            db.executescript(schema)
        finally:
            db.close()

    def test_existing_history_is_readable_but_cannot_modify_main(self):
        for table in ('operator_drafts_v1', 'operator_recipients_v1', 'operator_threads_v1'):
            with self.subTest(table=table):
                self.seed(f'CREATE TABLE {table}(value TEXT); INSERT INTO {table} VALUES (\'held\');')
                before = self.path.read_bytes()
                db = open_history(self.path, table=table)
                try:
                    self.assertEqual(db.execute('PRAGMA query_only').fetchone(), (1,))
                    self.assertEqual(db.execute('PRAGMA trusted_schema').fetchone(), (0,))
                    self.assertEqual(db.execute(f'SELECT value FROM main.{table}').fetchall(), [('held',)])
                    with self.assertRaises(sqlite3.OperationalError):
                        db.execute(f'UPDATE main.{table} SET value=\'changed\'')
                    db.execute('PRAGMA query_only=OFF')
                    with self.assertRaises(sqlite3.OperationalError):
                        db.execute(f'DELETE FROM main.{table}')
                finally:
                    db.close()
                self.assertEqual(self.path.read_bytes(), before)

    def test_missing_file_is_not_created(self):
        with self.assertRaises(ValueError):
            open_history(self.path, table='operator_drafts_v1')
        self.assertFalse(self.path.exists())

    def test_missing_schema_or_view_is_not_repaired(self):
        self.seed('CREATE TABLE other(value TEXT); CREATE VIEW operator_drafts_v1 AS SELECT * FROM other;')
        before = self.path.read_bytes()
        for table in ('operator_drafts_v1', 'operator_recipients_v1'):
            with self.subTest(table=table), self.assertRaises(ValueError):
                open_history(self.path, table=table)
        self.assertEqual(self.path.read_bytes(), before)

    def test_invalid_table_names_and_directories_rejected(self):
        self.seed('CREATE TABLE operator_drafts_v1(value TEXT);')
        for table in (None, [], 'other', 'operator_drafts_v1; DROP TABLE other'):
            with self.subTest(table=table), self.assertRaises(ValueError):
                open_history(self.path, table=table)
        with self.assertRaises(ValueError):
            open_history(self.path.parent, table='operator_drafts_v1')

    def test_symlink_rejected(self):
        self.seed('CREATE TABLE operator_drafts_v1(value TEXT);')
        link = self.path.with_name('link.sqlite3')
        try:
            link.symlink_to(self.path)
        except (OSError, NotImplementedError):
            self.skipTest('symlink creation unavailable on this host')
        with self.assertRaises(ValueError):
            open_history(link, table='operator_drafts_v1')
