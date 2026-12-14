"""Owned SQLite fixtures; capacity is advisory and never deletes history."""
import sqlite3
from contextlib import closing
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from nexus_exchange.opportunity_archive import archive_capacity, capacity_message
from nexus_exchange import opportunity_archive as archive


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


class RolloverInventoryTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:', isolation_level=None)
        self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE main.observations_v1 (opportunity_key TEXT, payload TEXT)')

    def report(self, row_limit=5):
        return archive.archive_rollover_inventory(self.db, row_limit=row_limit)

    def begin_read(self):
        self.db.execute('PRAGMA query_only=ON')
        self.db.execute('BEGIN')

    def insert(self, keys):
        self.db.executemany('INSERT INTO main.observations_v1 VALUES (?,?)',
                            [(key, 'private fixture') for key in keys])

    def test_exact_counts_are_advisory_and_ignore_temp_shadow(self):
        self.insert(['a'*64, 'a'*64, 'b'*64, 'b'*64, 'b'*64])
        self.db.execute('CREATE TEMP TABLE observations_v1 (opportunity_key TEXT, payload TEXT)')
        self.begin_read()
        self.assertEqual(self.report(), dict(observations_at_least=5, count_exact=True,
            distinct_release_count=2, additional_observation_count=3,
            reference_coverage_verified=False, backup_verified=False, removal_authorized=False))
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM main.observations_v1').fetchone(), (5,))

    def test_rollover_message_is_advisory(self):
        self.insert(['a'*64, 'a'*64, 'b'*64])
        self.begin_read()
        message = archive.rollover_message(self.report())
        self.assertIn('Distinct release identities: 2', message)
        self.assertIn('additional historical observations: 1', message)
        self.assertIn('Backup and reference coverage not verified', message)
        self.assertIn('No removal authorized', message)

    def test_over_limit_message_withholds_counts(self):
        self.insert(['a'*64]*8)
        self.begin_read()
        message = archive.rollover_message(self.report())
        self.assertIn('incomplete', message)
        self.assertIn('No removal authorized', message)
        self.assertNotIn('None', message)

    def test_empty_archive(self):
        self.begin_read()
        result = self.report()
        self.assertEqual((result['distinct_release_count'], result['additional_observation_count']), (0, 0))

    def test_over_limit_is_not_a_complete_inventory(self):
        self.insert(['a'*64]*8)
        self.begin_read()
        result = self.report()
        self.assertEqual(result['observations_at_least'], 6)
        self.assertIs(result['count_exact'], False)
        self.assertIsNone(result['distinct_release_count'])
        self.assertIsNone(result['additional_observation_count'])
        self.assertIs(result['removal_authorized'], False)

    def test_requires_read_only_transaction_and_bounded_limits(self):
        with self.assertRaises(ValueError):
            self.report()
        self.db.execute('BEGIN')
        with self.assertRaises(ValueError):
            self.report()
        self.db.execute('ROLLBACK')
        self.db.execute('PRAGMA query_only=ON')
        with self.assertRaises(ValueError):
            self.report()
        self.db.execute('BEGIN')
        for bad in (True, 0, -1, archive.MAX_ROWS+1):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.report(row_limit=bad)

    def test_malformed_identity_rejects_without_disclosing_payload(self):
        for bad in (None, 'a'*63, 'A'*64, 'x'*64, 'a'*10000, 'a'*62+'\x00a', 'é'*32, b'a'*64):
            with self.subTest(bad_type=type(bad).__name__):
                self.db.execute('PRAGMA query_only=OFF')
                self.db.execute('DELETE FROM main.observations_v1')
                self.insert([bad])
                self.begin_read()
                with self.assertRaisesRegex(ValueError, 'invalid archive observation identity'):
                    self.report()
                self.db.execute('ROLLBACK')

    def test_snapshot_is_stable_across_concurrent_append(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'archive.sqlite3'
            with closing(sqlite3.connect(path)) as writer, writer:
                writer.execute('PRAGMA journal_mode=WAL')
                writer.execute('CREATE TABLE observations_v1 (opportunity_key TEXT, payload TEXT)')
                writer.execute('INSERT INTO observations_v1 VALUES (?,?)', ('a'*64, 'first'))
            with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, isolation_level=None)) as reader:
                reader.execute('PRAGMA query_only=ON')
                reader.execute('BEGIN')
                before = archive.archive_rollover_inventory(reader, row_limit=5)
                with closing(sqlite3.connect(path)) as writer, writer:
                    writer.execute('INSERT INTO observations_v1 VALUES (?,?)', ('a'*64, 'second'))
                self.assertEqual(archive.archive_rollover_inventory(reader, row_limit=5), before)
                reader.execute('ROLLBACK')
                reader.execute('BEGIN')
                self.assertEqual(archive.archive_rollover_inventory(reader, row_limit=5)['additional_observation_count'], 1)
