"""Persistent marker quarantine on owned synthetic SQLite fixtures."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from nexus_exchange import advisory_launch_marker as marker
from nexus_exchange.ollama_worker_admission import _SCHEMA


class WorkerMarkerQuarantineTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / 'marker.sqlite'
        self.db = self.connect()
        marker.initialize(self.db)
        self.token = 'a' * 64

    def connect(self):
        db = sqlite3.connect(self.path, isolation_level=None, timeout=0)
        self.addCleanup(db.close)
        db.execute('PRAGMA main.synchronous=FULL')
        return db

    def provision(self):
        self.db.execute(_SCHEMA)

    def binding(self, token=None):
        self.db.execute('INSERT INTO main.advisory_worker_binding_v1 VALUES (?,?,?)',
                        (self.token if token is None else token, 'b'*64, 'c'*64))

    def test_legacy_and_empty_binding_table_preserve_marker_cycle(self):
        for setup in (lambda: None, self.provision):
            setup()
            marker.arm(self.db, self.token)
            marker.require_armed(self.db, self.token)
            marker.clear(self.db, self.token)
            self.assertFalse(marker.live_pending(self.db))

    def test_consumed_binding_blocks_legacy_clear_after_reopen(self):
        self.provision()
        marker.arm(self.db, self.token)
        self.binding()
        self.db.close()
        other = self.connect()
        with self.assertRaises(PermissionError):
            marker.clear(other, self.token)
        self.assertFalse(other.in_transaction)
        self.assertTrue(marker.live_pending(other))
        marker.require_armed(other, self.token)
        self.assertEqual(other.execute('SELECT count(*) FROM main.advisory_worker_binding_v1').fetchone(), (1,))

    def test_orphan_binding_prevents_idle_report_and_new_arm(self):
        self.provision()
        self.binding()
        other = self.connect()
        for operation in (lambda: marker.live_pending(other),
                          lambda: marker.arm(other, 'f'*64)):
            with self.assertRaises(PermissionError):
                operation()
            self.assertFalse(other.in_transaction)
        self.assertEqual(other.execute('SELECT count(*) FROM main.advisory_launch_v1').fetchone(), (0,))

    def test_corrupt_binding_still_blocks_clear(self):
        self.provision()
        marker.arm(self.db, self.token)
        self.binding(b'foreign corrupt token')
        with self.assertRaises(PermissionError):
            marker.clear(self.db, self.token)
        marker.require_armed(self.db, self.token)

    def test_unexpected_binding_schema_blocks_mutation(self):
        marker.arm(self.db, self.token)
        self.db.execute('CREATE TABLE main.advisory_worker_binding_v1 (wrong TEXT)')
        with self.assertRaises(PermissionError):
            marker.clear(self.db, self.token)
        marker.require_armed(self.db, self.token)

    def test_temp_shadow_cannot_hide_binding(self):
        self.provision()
        marker.arm(self.db, self.token)
        self.binding()
        self.db.execute('CREATE TEMP TABLE advisory_worker_binding_v1 (wrong TEXT)')
        with self.assertRaises(PermissionError):
            marker.clear(self.db, self.token)
        marker.require_armed(self.db, self.token)

    def test_existing_transaction_is_not_rolled_back(self):
        self.provision()
        self.db.execute('BEGIN IMMEDIATE')
        try:
            with self.assertRaises(PermissionError):
                marker.arm(self.db, self.token)
            self.assertTrue(self.db.in_transaction)
        finally:
            self.db.execute('ROLLBACK')
