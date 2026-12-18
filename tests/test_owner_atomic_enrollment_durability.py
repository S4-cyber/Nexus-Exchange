import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from nexus_exchange.owner_atomic_enrollment import _initialize_disabled_rows

class DurabilityTests(TestCase):
    def test_each_persistent_mode_requires_extra_and_persists_disabled_rows(self):
        with TemporaryDirectory() as root:
            for mode in ('delete', 'truncate', 'persist', 'wal'):
                with self.subTest(mode=mode):
                    path = Path(root) / (mode + '.sqlite3')
                    db = sqlite3.connect(path, isolation_level=None)
                    try:
                        self.assertEqual(db.execute(f'PRAGMA journal_mode={mode}').fetchone(), (mode,))
                        _initialize_disabled_rows(db, 'a'*32, bytes(32), bytes(range(32)))
                        self.assertEqual(db.execute('PRAGMA main.synchronous').fetchone(), (3,))
                        self.assertFalse(db.in_transaction)
                    finally:
                        db.close()
                    reopened = sqlite3.connect(path)
                    try:
                        self.assertEqual(reopened.execute('SELECT * FROM owner_epoch').fetchall(), [(1, 'a'*32, 1, 0)])
                        self.assertEqual(reopened.execute('SELECT * FROM owner_passphrase').fetchall(), [(1, 'a'*32, bytes(32), bytes(range(32)), 0)])
                        self.assertEqual(reopened.execute('SELECT * FROM owner_login_claim').fetchall(), [])
                    finally:
                        reopened.close()

    def test_unavailable_extra_durability_denies_before_schema_writes(self):
        with TemporaryDirectory() as root:
            for decision in (sqlite3.SQLITE_IGNORE, sqlite3.SQLITE_DENY):
                with self.subTest(decision=decision):
                    db = sqlite3.connect(Path(root) / f'{decision}.sqlite3', isolation_level=None)
                    try:
                        attempted = []
                        def authorize(action, arg1, arg2, database, trigger):
                            if action == sqlite3.SQLITE_PRAGMA and arg1.lower() == 'synchronous' and (arg2 or '').lower() == 'extra':
                                attempted.append(arg2)
                                return decision
                            return sqlite3.SQLITE_OK
                        db.set_authorizer(authorize)
                        with self.assertRaises(PermissionError):
                            _initialize_disabled_rows(db, 'a'*32, bytes(32), bytes(range(32)))
                        self.assertEqual(len(attempted), 1)
                        self.assertFalse(db.in_transaction)
                        self.assertEqual(db.execute('SELECT name FROM main.sqlite_master').fetchall(), [])
                    finally:
                        db.close()
