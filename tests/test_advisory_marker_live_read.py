"""Owned SQLite fixtures for the live admission read boundary."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from nexus_exchange import advisory_launch_marker as marker


class AdvisoryMarkerLiveReadTests(unittest.TestCase):
    def test_live_read_rejects_missing_marker_but_snapshot_allows_legacy(self):
        with closing(sqlite3.connect(':memory:', isolation_level=None)) as db:
            self.assertFalse(marker.validate_snapshot(db))
            with self.assertRaisesRegex(ValueError, 'missing'):
                marker.live_pending(db)
            self.assertFalse(db.in_transaction)

    def test_live_read_rejects_schema_drift_without_mutating_records(self):
        for ddl in (
            'CREATE TABLE advisory_launch_v1(slot INTEGER, reservation_id TEXT)',
            'CREATE VIEW advisory_launch_v1 AS SELECT 1 AS slot, NULL AS reservation_id WHERE 0',
        ):
            with self.subTest(ddl=ddl), closing(sqlite3.connect(':memory:', isolation_level=None)) as db:
                marker.initialize(db)
                db.execute('DROP TABLE advisory_launch_v1')
                db.execute(ddl)
                before = db.total_changes
                with self.assertRaisesRegex(ValueError, 'schema'):
                    marker.live_pending(db)
                self.assertEqual(db.total_changes, before)
                self.assertFalse(db.in_transaction)

    def test_live_read_rejects_trigger_and_relationship(self):
        for ddl, reason in (
            ('CREATE TEMP TRIGGER bad AFTER INSERT ON main.advisory_launch_v1 BEGIN SELECT 1; END', 'trigger'),
            ('CREATE TABLE dependent (slot INTEGER REFERENCES advisory_launch_v1(slot))', 'foreign key'),
        ):
            with self.subTest(ddl=ddl), closing(sqlite3.connect(':memory:', isolation_level=None)) as db:
                marker.initialize(db)
                marker.arm(db, 'a' * 64)
                db.execute(ddl)
                with self.assertRaisesRegex(ValueError, reason):
                    marker.live_pending(db)
                self.assertEqual(marker._read(db), 'a' * 64)
                self.assertFalse(db.in_transaction)

    def test_live_read_requires_durable_settings_but_diagnostic_is_readable(self):
        with tempfile.TemporaryDirectory() as temp, closing(sqlite3.connect(Path(temp) / 'events.sqlite3', isolation_level=None)) as db:
            marker.initialize(db)
            marker.arm(db, 'a' * 64)
            db.execute('PRAGMA synchronous=OFF')
            self.assertTrue(marker.pending(db))
            with self.assertRaisesRegex(PermissionError, 'durability'):
                marker.live_pending(db)
            self.assertFalse(db.in_transaction)
            self.assertTrue(marker.validate_snapshot(db))

    def test_live_read_uses_one_transaction_and_preserves_caller_transaction(self):
        with closing(sqlite3.connect(':memory:', isolation_level=None)) as db:
            marker.initialize(db)
            trace = []
            db.set_trace_callback(trace.append)
            self.assertFalse(marker.live_pending(db))
            begin = trace.index('BEGIN')
            commit = trace.index('COMMIT')
            self.assertTrue(any('pragma_table_xinfo' in s for s in trace[begin:commit]))
            self.assertTrue(any('LIMIT 2' in s for s in trace[begin:commit]))
            marker.arm(db, 'a' * 64)
            self.assertTrue(marker.live_pending(db))
            db.execute('BEGIN')
            with self.assertRaisesRegex(PermissionError, 'autocommit'):
                marker.live_pending(db)
            self.assertTrue(db.in_transaction)
            db.execute('ROLLBACK')
