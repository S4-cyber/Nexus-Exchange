"""Synthetic closed-snapshot runtime row projection checks."""
import sqlite3
import unittest
from contextlib import closing
from nexus_exchange.database_backup import _read_runtime_rows


class BackupRuntimeProjectionTests(unittest.TestCase):
    def test_valid_runtime_row_preserved(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('CREATE TABLE runtime_guard_v1(slot,state,reason,revision,changed_at)')
            row = (1, 'halted', 'shutdown', 7, '2026-12-13T00:00:00.000000+00:00')
            db.execute('INSERT INTO runtime_guard_v1 VALUES (?,?,?,?,?)', row)
            self.assertEqual(_read_runtime_rows(db), [row])

    def test_oversized_and_wrong_type_fields_project_to_null(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('CREATE TABLE runtime_guard_v1(slot,state,reason,revision,changed_at)')
            db.execute('INSERT INTO runtime_guard_v1 VALUES (zeroblob(1048576), printf(\'%.*c\', 1048576, \'x\'), zeroblob(1048576), \'7\', printf(\'%.*c\', 1048576, \'x\'))')
            self.assertEqual(_read_runtime_rows(db), [(None, None, None, None, None)])

    def test_nul_padded_text_not_returned(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('CREATE TABLE runtime_guard_v1(slot,state,reason,revision,changed_at)')
            db.execute('INSERT INTO runtime_guard_v1 VALUES (?,?,?,?,?)', (1, 'halted\0'+'x'*100000, 'shutdown', 7, '2026-12-13T00:00:00.000000+00:00'))
            self.assertIsNone(_read_runtime_rows(db)[0][1])

    def test_duplicate_row_detection_is_bounded(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('CREATE TABLE runtime_guard_v1(slot,state,reason,revision,changed_at)')
            db.executemany('INSERT INTO runtime_guard_v1 VALUES (?,?,?,?,?)', [(1, 'halted', 'shutdown', 7, '2026-12-13T00:00:00.000000+00:00')]*1000)
            self.assertEqual(len(_read_runtime_rows(db)), 2)


if __name__ == '__main__':
    unittest.main()
