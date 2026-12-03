import sqlite3
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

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

    def test_regular_looking_reparse_file_rejected_without_open(self):
        self.seed('CREATE TABLE operator_drafts_v1(value TEXT);')
        info = self.path.stat()
        reparse = SimpleNamespace(st_mode=info.st_mode, st_dev=info.st_dev,
                                  st_ino=info.st_ino, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        with patch.object(Path, 'lstat', return_value=reparse), \
                patch('nexus_exchange.operator_history_read.sqlite3.connect') as connect:
            with self.assertRaises(ValueError):
                open_history(self.path, table='operator_drafts_v1')
            connect.assert_not_called()

    def test_replacement_during_connection_rejected_and_closed(self):
        self.seed('CREATE TABLE operator_drafts_v1(value TEXT);')
        original = self.path.with_name('original.sqlite3')
        replacement = self.path.with_name('replacement.sqlite3')
        with sqlite3.connect(replacement) as db:
            db.execute('CREATE TABLE operator_drafts_v1(value TEXT)')
            db.execute("INSERT INTO operator_drafts_v1 VALUES ('replacement')")
        db.close()
        if not self.path.stat().st_ino or not replacement.stat().st_ino:
            self.skipTest('filesystem file identity unavailable')
        connect = sqlite3.connect
        opened = []
        def swap(*args, **kwargs):
            self.path.rename(original)
            replacement.rename(self.path)
            result = connect(*args, **kwargs)
            opened.append(result)
            return result
        try:
            with patch('nexus_exchange.operator_history_read.sqlite3.connect', side_effect=swap):
                with self.assertRaisesRegex(ValueError, 'history database changed'):
                    open_history(self.path, table='operator_drafts_v1')
            self.assertEqual(len(opened), 1)
            with self.assertRaises(sqlite3.ProgrammingError):
                opened[0].execute('SELECT 1')
        finally:
            for db in opened:
                db.close()
