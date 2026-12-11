"""Owned SQLite fixtures: quarantine must not mutate dependent records."""
from contextlib import closing
import sqlite3
import unittest

from nexus_exchange import advisory_launch_marker as marker


class AdvisoryMarkerRelationshipTests(unittest.TestCase):
    def test_case_variant_table_is_not_legacy_absence(self):
        with closing(sqlite3.connect(':memory:', isolation_level=None)) as db:
            db.execute('CREATE TABLE ADVISORY_LAUNCH_V1 (slot INTEGER PRIMARY KEY CHECK(slot=1), reservation_id TEXT NOT NULL)')
            db.execute('INSERT INTO ADVISORY_LAUNCH_V1 VALUES (1,?)', ('a' * 64,))
            self.assertTrue(marker.validate_snapshot(db))

    def test_case_variant_view_is_not_legacy_absence(self):
        with closing(sqlite3.connect(':memory:', isolation_level=None)) as db:
            db.execute('CREATE VIEW ADVISORY_LAUNCH_V1 AS SELECT 1 AS slot, NULL AS reservation_id')
            with self.assertRaisesRegex(ValueError, 'schema'):
                marker.validate_snapshot(db)

    def test_incoming_relationship_cannot_cascade_on_clear(self):
        for enforcement in ('ON', 'OFF'):
            with self.subTest(enforcement=enforcement), closing(sqlite3.connect(':memory:', isolation_level=None)) as db:
                marker.initialize(db)
                db.execute('PRAGMA foreign_keys=ON')
                marker.arm(db, 'a' * 64)
                db.execute('CREATE TABLE retained (slot INTEGER REFERENCES ADVISORY_LAUNCH_V1(slot) ON DELETE CASCADE)')
                db.execute('INSERT INTO retained VALUES (1)')
                db.execute('PRAGMA foreign_keys=' + enforcement)
                with self.assertRaisesRegex(PermissionError, 'foreign key'):
                    marker.clear(db, 'a' * 64)
                self.assertFalse(db.in_transaction)
                self.assertTrue(marker.pending(db))
                self.assertEqual(db.execute('SELECT slot FROM retained').fetchall(), [(1,)])
                with self.assertRaisesRegex(ValueError, 'foreign key'):
                    marker.validate_snapshot(db)

    def test_outgoing_relationship_rejected_before_initialization(self):
        with closing(sqlite3.connect(':memory:', isolation_level=None)) as db:
            db.execute('CREATE TABLE unrelated (id TEXT PRIMARY KEY)')
            db.execute('CREATE TABLE advisory_launch_v1 (slot INTEGER PRIMARY KEY CHECK(slot=1), reservation_id TEXT NOT NULL REFERENCES unrelated(id))')
            with self.assertRaisesRegex(ValueError, 'foreign key'):
                marker.initialize(db)
            with self.assertRaisesRegex(PermissionError, 'foreign key'):
                marker.arm(db, 'a' * 64)
            self.assertFalse(marker.pending(db))
            self.assertFalse(db.in_transaction)

    def test_unrelated_relationship_and_custom_decoder_remain_supported(self):
        with closing(sqlite3.connect(':memory:', isolation_level=None)) as db:
            db.execute('CREATE TABLE parent (id INTEGER PRIMARY KEY)')
            db.execute('CREATE TABLE child (id INTEGER REFERENCES parent(id))')
            marker.initialize(db)
            seen = []
            def decode(raw):
                seen.append(raw)
                return raw.decode('utf-8')
            db.text_factory = decode
            marker.arm(db, 'a' * 64)
            self.assertTrue(marker.validate_snapshot(db))
            marker.clear(db, 'a' * 64)
            self.assertFalse(marker.pending(db))
            self.assertEqual(seen, [])
