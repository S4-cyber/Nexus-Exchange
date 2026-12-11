"""Reject virtual tables masquerading as retained Operator history."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from nexus_exchange.operator_history_read import guard_obligation_write, open_history


class HistoryVirtualSchemaTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'history.sqlite3'

    def seed(self, script):
        db = sqlite3.connect(self.path)
        try:
            db.executescript(script)
        except sqlite3.OperationalError as exc:
            if 'no such module: fts5' in str(exc):
                self.skipTest('SQLite FTS5 unavailable on this host')
            raise
        finally:
            db.close()

    def test_read_rejects_virtual_primary_table(self):
        self.seed('CREATE VIRTUAL TABLE operator_drafts_v1 USING fts5(value);')
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'schema missing or ambiguous'):
            open_history(self.path, table='operator_drafts_v1').close()
        self.assertEqual(self.path.read_bytes(), before)

    def test_read_rejects_virtual_companion_table(self):
        self.seed('CREATE TABLE sim_invoices_v1(value TEXT); '
                  'CREATE VIRTUAL TABLE sim_receipts_v1 USING fts5(value);')
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'schema missing or ambiguous'):
            open_history(self.path, table='sim_invoices_v1').close()
        self.assertEqual(self.path.read_bytes(), before)

    def test_write_guard_rejects_virtual_companion_table(self):
        self.seed('CREATE TABLE csv_obligations_v1(value TEXT); '
                  'CREATE VIRTUAL TABLE csv_obligation_notes_v1 USING fts5(value);')
        before = self.path.read_bytes()
        db = sqlite3.connect(self.path)
        try:
            db.execute('BEGIN IMMEDIATE')
            with self.assertRaisesRegex(ValueError, 'table missing or ambiguous'):
                guard_obligation_write(db)
        finally:
            db.rollback()
            db.close()
        self.assertEqual(self.path.read_bytes(), before)

    def test_ordinary_tables_still_admitted(self):
        self.seed('CREATE TABLE csv_obligations_v1(value TEXT); '
                  'CREATE TABLE csv_obligation_notes_v1(value TEXT);')
        db = open_history(self.path, table='csv_obligations_v1')
        try:
            self.assertEqual(db.execute('PRAGMA query_only').fetchone(), (1,))
        finally:
            db.close()
        db = sqlite3.connect(self.path)
        try:
            db.execute('BEGIN IMMEDIATE')
            guard_obligation_write(db)
        finally:
            db.rollback()
            db.close()
