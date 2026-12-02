"""Owned SQLite fixtures: live mutations must use the durable main table."""
import sqlite3
import unittest
from contextlib import closing

from nexus_exchange import advisory_launch_marker as marker


class AdvisoryMarkerLiveSchemaTests(unittest.TestCase):
    def test_temporary_shadow_cannot_hide_or_redirect_durable_marker(self):
        with closing(sqlite3.connect(':memory:', isolation_level=None)) as db:
            marker.initialize(db)
            marker.arm(db, 'a' * 64)
            db.execute('CREATE TEMP TABLE advisory_launch_v1(slot INTEGER, reservation_id TEXT)')
            self.assertTrue(marker.pending(db))
            self.assertTrue(marker.validate_snapshot(db))
            with self.assertRaises(PermissionError):
                marker.arm(db, 'b' * 64)
            marker.clear(db, 'a' * 64)
            self.assertFalse(marker.pending(db))
            marker.arm(db, 'b' * 64)
            self.assertEqual(db.execute('SELECT reservation_id FROM main.advisory_launch_v1').fetchone(), ('b' * 64,))
            self.assertEqual(db.execute('SELECT COUNT(*) FROM temp.advisory_launch_v1').fetchone(), (0,))

    def test_side_effect_only_triggers_rejected_before_mutation(self):
        for temporary in ('', 'TEMP '):
            for operation in ('INSERT', 'DELETE'):
                with self.subTest(temporary=temporary, operation=operation), closing(sqlite3.connect(':memory:', isolation_level=None)) as db:
                    marker.initialize(db)
                    if operation == 'DELETE':
                        marker.arm(db, 'a' * 64)
                    db.execute('CREATE TABLE sentinel (value INTEGER)')
                    db.execute(f'CREATE {temporary}TRIGGER side_effect AFTER {operation} ON main.advisory_launch_v1 '
                               'BEGIN INSERT INTO sentinel VALUES (1); END')
                    with self.assertRaises(PermissionError):
                        (marker.arm if operation == 'INSERT' else marker.clear)(db, 'a' * 64)
                    self.assertFalse(db.in_transaction)
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM sentinel').fetchone(), (0,))
                    self.assertEqual(marker.pending(db), operation == 'DELETE')
                    with self.assertRaisesRegex(ValueError, 'trigger'):
                        marker.validate_snapshot(db)

    def test_initialize_rejects_preexisting_malformed_main_table(self):
        with closing(sqlite3.connect(':memory:', isolation_level=None)) as db:
            db.execute('CREATE TABLE advisory_launch_v1(slot INTEGER, reservation_id TEXT)')
            with self.assertRaisesRegex(ValueError, 'schema'):
                marker.initialize(db)
            with self.assertRaises(PermissionError):
                marker.arm(db, 'a' * 64)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM main.advisory_launch_v1').fetchone(), (0,))

    def test_missing_main_table_cannot_be_replaced_by_temp_table(self):
        with closing(sqlite3.connect(':memory:', isolation_level=None)) as db:
            db.execute('CREATE TEMP TABLE advisory_launch_v1(slot INTEGER, reservation_id TEXT)')
            self.assertFalse(marker.validate_snapshot(db))
            with self.assertRaises(PermissionError):
                marker.arm(db, 'a' * 64)
            marker.initialize(db)
            marker.arm(db, 'a' * 64)
            self.assertTrue(marker.pending(db))
            self.assertEqual(db.execute('SELECT COUNT(*) FROM temp.advisory_launch_v1').fetchone(), (0,))
