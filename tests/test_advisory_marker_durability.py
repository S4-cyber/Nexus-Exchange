"""Owned fixtures: disk-backed quarantine must retain crash-safe settings."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from nexus_exchange import advisory_launch_marker as marker


class AdvisoryMarkerDurabilityTests(unittest.TestCase):
    def test_initialize_rejects_volatile_disk_journal_before_creating_marker(self):
        for mode in ('OFF', 'MEMORY'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                with closing(sqlite3.connect(Path(directory) / 'events.sqlite3', isolation_level=None)) as db:
                    self.assertEqual(db.execute(f'PRAGMA main.journal_mode={mode}').fetchone(), (mode.lower(),))
                    with self.assertRaisesRegex(PermissionError, 'durability'):
                        marker.initialize(db)
                    self.assertEqual(db.execute("SELECT name FROM main.sqlite_master WHERE name='advisory_launch_v1'").fetchall(), [])
                    self.assertFalse(db.in_transaction)

    def test_unsafe_settings_deny_arm_and_clear_without_changing_marker(self):
        for setting in ('synchronous=OFF', 'synchronous=NORMAL', 'journal_mode=OFF', 'journal_mode=MEMORY'):
            with self.subTest(setting=setting), tempfile.TemporaryDirectory() as directory:
                with closing(sqlite3.connect(Path(directory) / 'events.sqlite3', isolation_level=None)) as db:
                    marker.initialize(db)
                    db.execute('PRAGMA main.' + setting).fetchall()
                    with self.assertRaisesRegex(PermissionError, 'durability'):
                        marker.arm(db, 'a' * 64)
                    self.assertFalse(marker.pending(db))
                    self.assertFalse(db.in_transaction)
                    db.execute('PRAGMA main.journal_mode=DELETE').fetchall()
                    db.execute('PRAGMA main.synchronous=FULL')
                    marker.arm(db, 'a' * 64)
                    db.execute('PRAGMA main.' + setting).fetchall()
                    with self.assertRaisesRegex(PermissionError, 'durability'):
                        marker.clear(db, 'a' * 64)
                    self.assertTrue(marker.pending(db))
                    self.assertFalse(db.in_transaction)
                    db.execute('PRAGMA main.journal_mode=DELETE').fetchall()
                    db.execute('PRAGMA main.synchronous=FULL')
                    marker.clear(db, 'a' * 64)
                    self.assertFalse(marker.pending(db))

    def test_safe_disk_modes_and_reopen(self):
        for mode in ('DELETE', 'TRUNCATE', 'PERSIST', 'WAL'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'events.sqlite3'
                with closing(sqlite3.connect(path, isolation_level=None)) as db:
                    self.assertEqual(db.execute(f'PRAGMA main.journal_mode={mode}').fetchone(), (mode.lower(),))
                    marker.initialize(db)
                    marker.arm(db, 'a' * 64)
                with closing(sqlite3.connect(path, isolation_level=None)) as db:
                    marker.initialize(db)
                    self.assertTrue(marker.pending(db))
                    marker.clear(db, 'a' * 64)
                    self.assertFalse(marker.pending(db))

    def test_memory_fixture_and_read_only_snapshot_remain_supported(self):
        with closing(sqlite3.connect(':memory:', isolation_level=None)) as db:
            marker.initialize(db)
            marker.arm(db, 'a' * 64)
            db.execute('PRAGMA main.synchronous=OFF')
            db.execute('PRAGMA query_only=ON')
            self.assertTrue(marker.validate_snapshot(db))
            db.execute('PRAGMA query_only=OFF')
            with self.assertRaisesRegex(PermissionError, 'durability'):
                marker.clear(db, 'a' * 64)
            db.execute('PRAGMA main.synchronous=FULL')
            marker.clear(db, 'a' * 64)
            self.assertFalse(marker.pending(db))

    def test_durability_checks_do_not_decode_metadata_text(self):
        with closing(sqlite3.connect(':memory:', isolation_level=None)) as db:
            marker.initialize(db)
            seen = []
            def decode(raw):
                seen.append(raw)
                return raw.decode('utf-8')
            db.text_factory = decode
            marker.arm(db, 'a' * 64)
            marker.clear(db, 'a' * 64)
            self.assertEqual(seen, [])
