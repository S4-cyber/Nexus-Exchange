"""Synthetic closed SQLite snapshot admission checks."""
import sqlite3
import unittest
from contextlib import closing
from unittest.mock import Mock

from nexus_exchange.database_backup import (_configure_snapshot_connection,
                                            _require_snapshot_schema)


class BackupSchemaPolicyTests(unittest.TestCase):
    def test_required_tables_without_projecting_unrelated_names(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('CREATE TABLE events(id)')
            db.execute('CREATE TABLE runtime_guard_v1(id)')
            db.execute('CREATE TABLE "' + 'x' * 100000 + '"(id)')
            def reject_text(raw):
                raise AssertionError('schema names must not cross into Python')
            db.text_factory = reject_text
            _require_snapshot_schema(db, ('events', 'runtime_guard_v1'))

    def test_missing_required_table_is_rejected(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('CREATE TABLE events(id)')
            with self.assertRaisesRegex(ValueError, 'schema mismatch'):
                _require_snapshot_schema(db, ('events', 'runtime_guard_v1'))

    def test_view_and_wrong_case_do_not_satisfy_required_table(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('CREATE TABLE EVENTS(id)')
            db.execute('CREATE VIEW runtime_guard_v1 AS SELECT id FROM EVENTS')
            for name in ('events', 'runtime_guard_v1'):
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'schema mismatch'):
                    _require_snapshot_schema(db, (name,))

    def test_connection_enforces_safe_read_only_settings(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('CREATE TABLE events(id)')
            for pragma in ('trusted_schema', 'ignore_check_constraints', 'writable_schema', 'read_uncommitted'):
                db.execute(f'PRAGMA {pragma}=ON')
            _configure_snapshot_connection(db)
            for pragma in ('trusted_schema', 'ignore_check_constraints', 'writable_schema', 'read_uncommitted'):
                self.assertEqual(db.execute(f'PRAGMA {pragma}').fetchone(), (0,))
            self.assertEqual(db.execute('PRAGMA query_only').fetchone(), (1,))
            with self.assertRaises(sqlite3.OperationalError):
                db.execute('INSERT INTO events VALUES (1)')

    def test_missing_or_unsafe_setting_fails_closed(self):
        for pragma, wrong in (('trusted_schema', None), ('query_only', (0,)),
                              ('ignore_check_constraints', (1,)), ('writable_schema', (1,)),
                              ('read_uncommitted', (1,))):
            with self.subTest(pragma=pragma), closing(sqlite3.connect(':memory:')) as db:
                proxy = Mock()
                def execute(sql):
                    if sql == f'PRAGMA {pragma}':
                        cursor = Mock()
                        cursor.fetchone.return_value = wrong
                        return cursor
                    return db.execute(sql)
                proxy.execute.side_effect = execute
                with self.assertRaisesRegex(ValueError, 'connection policy'):
                    _configure_snapshot_connection(proxy)


if __name__ == '__main__':
    unittest.main()
