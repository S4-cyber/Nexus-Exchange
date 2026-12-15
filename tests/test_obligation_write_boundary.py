import sqlite3
import unittest

from nexus_exchange.operator_history_read import guard_obligation_write


class ObligationWriteBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:', isolation_level=None)
        self.addCleanup(self.db.close)
        self.db.executescript('CREATE TABLE csv_obligations_v1(id TEXT); '
                              'CREATE TABLE csv_obligation_notes_v1(id TEXT);')

    def test_clean_schema_inside_transaction_only(self):
        with self.assertRaises(ValueError):
            guard_obligation_write(self.db)
        self.db.execute('BEGIN IMMEDIATE')
        guard_obligation_write(self.db)
        self.db.execute('ROLLBACK')

    def test_main_and_temp_triggers_denied(self):
        for prefix in ('', 'TEMP '):
            for table in ('csv_obligations_v1', 'csv_obligation_notes_v1'):
                with self.subTest(prefix=prefix, table=table):
                    self.db.execute(f'CREATE {prefix}TRIGGER blocked BEFORE INSERT ON main.{table} '
                                    'BEGIN SELECT RAISE(IGNORE); END')
                    self.db.execute('BEGIN IMMEDIATE')
                    with self.assertRaises(ValueError):
                        guard_obligation_write(self.db)
                    self.db.execute('ROLLBACK')
                    self.db.execute(f'DROP TRIGGER {"temp" if prefix else "main"}.blocked')

    def test_case_insensitive_temporary_shadow_denied(self):
        for definition in ('TABLE CSV_OBLIGATIONS_V1(id TEXT)',
                           'VIEW CSV_OBLIGATION_NOTES_V1 AS SELECT 1 AS id'):
            with self.subTest(definition=definition):
                self.db.execute('CREATE TEMP ' + definition)
                self.db.execute('BEGIN IMMEDIATE')
                with self.assertRaises(ValueError):
                    guard_obligation_write(self.db)
                self.db.execute('ROLLBACK')
                kind, name = definition.split(' ', 2)[:2]
                self.db.execute('DROP ' + kind + ' temp.' + name.split('(')[0])

    def test_missing_or_substituted_child_denied(self):
        self.db.execute('DROP TABLE csv_obligation_notes_v1')
        for substitute in (False, True):
            if substitute:
                self.db.execute('CREATE VIEW csv_obligation_notes_v1 AS SELECT 1 AS id')
            self.db.execute('BEGIN IMMEDIATE')
            with self.assertRaises(ValueError):
                guard_obligation_write(self.db)
            self.db.execute('ROLLBACK')
