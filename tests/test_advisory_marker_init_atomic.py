"""Owned database fixtures for atomic initialization and crash recovery."""
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from nexus_exchange import advisory_launch_marker as marker


class AdvisoryMarkerInitAtomicTests(unittest.TestCase):
    def test_rejected_initialization_does_not_create_marker(self):
        with closing(sqlite3.connect(':memory:', isolation_level=None)) as db:
            db.execute('CREATE TABLE retained (slot INTEGER REFERENCES advisory_launch_v1(slot))')
            before = db.execute('SELECT name, sql FROM main.sqlite_master').fetchall()
            with self.assertRaisesRegex(ValueError, 'foreign key'):
                marker.initialize(db)
            self.assertFalse(db.in_transaction)
            self.assertEqual(db.execute('SELECT name, sql FROM main.sqlite_master').fetchall(), before)

    def test_initialization_validates_inside_transaction(self):
        with closing(sqlite3.connect(':memory:', isolation_level=None)) as db:
            statements = []
            db.set_trace_callback(statements.append)
            marker.initialize(db)
            self.assertFalse(db.in_transaction)
            begin = statements.index('BEGIN IMMEDIATE')
            commit = statements.index('COMMIT')
            self.assertTrue(any('CREATE TABLE' in s for s in statements[begin:commit]))
            self.assertTrue(any('pragma_table_xinfo' in s for s in statements[begin:commit]))

    def test_invalid_existing_marker_preserved(self):
        with closing(sqlite3.connect(':memory:', isolation_level=None)) as db:
            marker.initialize(db)
            db.execute('INSERT INTO main.advisory_launch_v1 VALUES (1, ?)', ('bad',))
            with self.assertRaisesRegex(ValueError, 'reservation'):
                marker.initialize(db)
            self.assertFalse(db.in_transaction)
            self.assertEqual(db.execute('SELECT reservation_id FROM main.advisory_launch_v1').fetchone(), ('bad',))

    def test_committed_reservation_survives_abrupt_process_exit(self):
        root = Path(__file__).resolve().parents[1]
        for mode in ('delete', 'wal'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temp:
                path = Path(temp) / 'marker.sqlite3'
                code = ('import os, sqlite3, sys\n'
                        'from nexus_exchange import advisory_launch_marker as m\n'
                        'db = sqlite3.connect(sys.argv[1], isolation_level=None)\n'
                        'db.execute("PRAGMA journal_mode=" + sys.argv[2])\n'
                        'm.initialize(db)\n'
                        'm.arm(db, "a" * 64)\n'
                        'os._exit(23)\n')
                result = subprocess.run([sys.executable, '-c', code, str(path), mode],
                                        cwd=root, capture_output=True, timeout=15)
                self.assertEqual(result.returncode, 23, result.stderr)
                with closing(sqlite3.connect(path, isolation_level=None)) as db:
                    marker.initialize(db)
                    self.assertTrue(marker.validate_snapshot(db))
                    with self.assertRaisesRegex(PermissionError, 'unconfirmed'):
                        marker.arm(db, 'b' * 64)
                    self.assertTrue(marker.pending(db))
