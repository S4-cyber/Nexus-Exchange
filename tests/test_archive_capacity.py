"""Owned SQLite fixtures; capacity is advisory and never deletes history."""
import sqlite3
from contextlib import closing
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from nexus_exchange.opportunity_archive import archive_capacity, capacity_message


class ArchiveCapacityTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE main.observations_v1 (payload TEXT)')

    def populate(self, count):
        self.db.executemany('INSERT INTO main.observations_v1 VALUES (?)',
                            [('synthetic',)] * count)

    def report(self):
        return archive_capacity(self.db, row_limit=5, batch_limit=2)

    def test_empty_and_near_limit(self):
        self.assertEqual(self.report(), dict(observations_at_least=0, count_exact=True,
            row_limit=5, remaining=5, max_batch=2, state='AVAILABLE'))
        self.populate(4)
        self.assertEqual(self.report(), dict(observations_at_least=4, count_exact=True,
            row_limit=5, remaining=1, max_batch=2, state='NEAR_LIMIT'))
        self.assertIn('1 remaining', capacity_message(self.report()))

    def test_full_and_over_limit_are_distinct(self):
        self.populate(5)
        self.assertEqual(self.report()['state'], 'FULL')
        self.assertTrue(self.report()['count_exact'])
        self.populate(8)
        report = self.report()
        self.assertEqual(report, dict(observations_at_least=6, count_exact=False,
            row_limit=5, remaining=0, max_batch=2, state='OVER_LIMIT'))
        self.assertIn('at least 6', capacity_message(report))
        self.assertIn('review required', capacity_message(report))
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM main.observations_v1').fetchone()[0], 13)

    def test_temporary_shadow_cannot_hide_capacity(self):
        self.populate(5)
        self.db.execute('CREATE TEMP TABLE observations_v1 (payload TEXT)')
        self.assertEqual(self.report()['state'], 'FULL')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM temp.observations_v1').fetchone()[0], 0)

    def test_query_is_read_only_and_snapshot_consistent(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'archive.sqlite3'
            with closing(sqlite3.connect(path)) as writer, writer:
                writer.execute('PRAGMA journal_mode=WAL')
                writer.execute('CREATE TABLE observations_v1 (payload TEXT)')
                writer.execute('INSERT INTO observations_v1 VALUES (?)', ('private fixture',))
            reader = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, isolation_level=None)
            try:
                reader.execute('PRAGMA query_only=ON')
                reader.execute('BEGIN')
                before = archive_capacity(reader, row_limit=5, batch_limit=2)
                with closing(sqlite3.connect(path)) as writer, writer:
                    writer.execute('INSERT INTO observations_v1 VALUES (?)', ('new fixture',))
                self.assertEqual(archive_capacity(reader, row_limit=5, batch_limit=2), before)
                reader.execute('ROLLBACK')
                self.assertEqual(archive_capacity(reader, row_limit=5, batch_limit=2)['observations_at_least'], 2)
                self.assertNotIn('private fixture', repr(before))
            finally:
                reader.close()

    def test_invalid_limits_deny(self):
        for rows, batch in ((True, 1), (5, False), (0, 1), (5, 6), (5, 0), (10**100, 1)):
            with self.subTest(rows=rows, batch=batch), self.assertRaises(ValueError):
                archive_capacity(self.db, row_limit=rows, batch_limit=batch)
