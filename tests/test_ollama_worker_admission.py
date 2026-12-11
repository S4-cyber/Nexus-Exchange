"""Synthetic on-disk dispatch receipts; no processes or model calls."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from nexus_exchange import advisory_launch_marker as marker
from nexus_exchange.ollama_armed import initialize_dispatch_claims
from nexus_exchange.ollama_worker_admission import (
    initialize_worker_bindings, claim_worker_binding,
)


class WorkerAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'marker.sqlite'
        self.db = self.connect()
        self.addCleanup(self.db.close)
        marker.initialize(self.db)
        initialize_dispatch_claims(self.db)
        initialize_worker_bindings(self.db)
        self.ticket = dict(reservation_id='a'*64, request_sha256='b'*64,
                           plan_id='c'*64, attempt=1)
        self.digest = 'd'*64
        marker.arm(self.db, self.ticket['reservation_id'])
        self.db.execute('INSERT INTO main.advisory_dispatch_v1 VALUES (?,?,?)',
                        ('a'*64, 'b'*64, self.digest))

    def connect(self):
        db = sqlite3.connect(self.path, isolation_level=None, timeout=0)
        db.execute('PRAGMA main.synchronous=FULL')
        return db

    def claim(self, db=None, **changes):
        args = dict(ticket=self.ticket, expected_body_sha256=self.digest,
                    approved=True, halted=False) | changes
        return claim_worker_binding(self.db if db is None else db, **args)

    def test_durable_one_use_across_connections(self):
        self.assertIsNone(self.claim())
        other = self.connect()
        self.addCleanup(other.close)
        with self.assertRaises(PermissionError):
            self.claim(other)
        self.assertTrue(marker.live_pending(other))

    def test_denies_without_consent_or_exact_receipt(self):
        for changes in ({'approved': 1}, {'halted': None},
                        {'expected_body_sha256': 'e'*64},
                        {'ticket': self.ticket | {'request_sha256': 'e'*64}}):
            with self.subTest(changes=changes), self.assertRaises(PermissionError):
                self.claim(**changes)
        self.assertIsNone(self.claim())

    def test_missing_dispatch_receipt_denies(self):
        self.db.execute('DELETE FROM main.advisory_dispatch_v1')
        with self.assertRaises(PermissionError):
            self.claim()
        self.assertTrue(marker.live_pending(self.db))

    def test_missing_binding_schema_is_not_recreated(self):
        self.db.execute('DROP TABLE main.advisory_worker_binding_v1')
        with self.assertRaises(PermissionError):
            self.claim()
        with self.assertRaises(PermissionError):
            initialize_worker_bindings(self.db)
        self.assertIsNone(self.db.execute("SELECT 1 FROM main.sqlite_master WHERE name='advisory_worker_binding_v1'").fetchone())

    def test_corrupt_blob_key_denies_replay(self):
        self.db.execute('INSERT INTO main.advisory_worker_binding_v1 VALUES (?,?,?)',
                        (b'a'*64, 'b'*64, self.digest))
        with self.assertRaises(PermissionError):
            self.claim()

    def test_trigger_and_unsafe_durability_denied(self):
        self.db.execute('CREATE TEMP TRIGGER binding_trigger AFTER INSERT ON main.advisory_worker_binding_v1 BEGIN SELECT 1; END')
        with self.assertRaises(PermissionError):
            self.claim()
        self.db.execute('DROP TRIGGER temp.binding_trigger')
        self.db.execute('PRAGMA main.synchronous=OFF')
        with self.assertRaises(PermissionError):
            self.claim()
        self.db.execute('PRAGMA main.synchronous=FULL')
        self.assertIsNone(self.claim())

    def test_competing_writer_denied_without_consuming(self):
        other = self.connect()
        self.addCleanup(other.close)
        other.execute('BEGIN IMMEDIATE')
        try:
            with self.assertRaises(PermissionError):
                self.claim()
        finally:
            other.execute('ROLLBACK')
        self.assertIsNone(self.claim())

    def test_provisioning_is_never_repeated(self):
        with self.assertRaises(PermissionError):
            initialize_worker_bindings(self.db)
        self.assertIsNone(self.claim())
        with self.assertRaises(PermissionError):
            initialize_worker_bindings(self.db)
