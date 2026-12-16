import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from nexus_exchange.owner_atomic_enrollment import _initialize_disabled_rows


class OwnerAtomicEnrollmentTests(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / 'candidate.sqlite3'
        self.db = sqlite3.connect(self.path, isolation_level=None)
        self.addCleanup(self.db.close)
        self.subject = 'a' * 32
        self.salt = bytes(32)
        self.verifier = bytes(range(32))

    def initialize(self):
        _initialize_disabled_rows(self.db, self.subject, self.salt, self.verifier)

    def schema(self):
        return self.db.execute('SELECT name FROM main.sqlite_master ORDER BY name').fetchall()

    def test_disabled_rows_survive_reopen_without_claims(self):
        self.initialize()
        reopened = sqlite3.connect(self.path)
        try:
            self.assertEqual(reopened.execute('SELECT * FROM owner_epoch').fetchall(),
                             [(1, self.subject, 1, 0)])
            self.assertEqual(reopened.execute('SELECT * FROM owner_passphrase').fetchall(),
                             [(1, self.subject, self.salt, self.verifier, 0)])
            self.assertEqual(reopened.execute('SELECT * FROM owner_login_claim').fetchall(), [])
        finally:
            reopened.close()
        with self.assertRaises(PermissionError):
            self.initialize()
        self.assertEqual(len(self.schema()), 3)

    def test_failed_credential_insert_rolls_back_schema_and_epoch(self):
        def authorize(action, arg1, arg2, database, trigger):
            if action == sqlite3.SQLITE_INSERT and arg1 == 'owner_passphrase':
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        self.db.set_authorizer(authorize)
        try:
            with self.assertRaises(PermissionError):
                self.initialize()
        finally:
            self.db.set_authorizer(None)
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.schema(), [])
        reopened = sqlite3.connect(self.path)
        try:
            self.assertEqual(reopened.execute('SELECT name FROM sqlite_master').fetchall(), [])
        finally:
            reopened.close()

    def test_existing_or_versioned_database_denies_unchanged(self):
        self.db.execute('PRAGMA user_version=1')
        with self.assertRaises(PermissionError):
            self.initialize()
        self.assertEqual(self.schema(), [])
        self.db.execute('PRAGMA user_version=0')
        self.db.execute('CREATE TABLE existing (value INTEGER)')
        self.db.execute('INSERT INTO existing VALUES (42)')
        with self.assertRaises(PermissionError):
            self.initialize()
        self.assertEqual(self.schema(), [('existing',)])
        self.assertEqual(self.db.execute('SELECT * FROM existing').fetchall(), [(42,)])

    def test_caller_transaction_is_not_rolled_back(self):
        self.db.execute('BEGIN')
        self.db.execute('CREATE TABLE pending (value INTEGER)')
        with self.assertRaises(PermissionError):
            self.initialize()
        self.assertTrue(self.db.in_transaction)
        self.assertEqual(self.schema(), [('pending',)])
        self.db.execute('ROLLBACK')
        self.assertEqual(self.schema(), [])

    def test_attached_temp_and_memory_databases_deny(self):
        self.db.execute("ATTACH DATABASE ':memory:' AS extra")
        with self.assertRaises(PermissionError):
            self.initialize()
        self.db.execute('DETACH DATABASE extra')
        self.db.execute('CREATE TEMP TABLE shadow (value INTEGER)')
        with self.assertRaises(PermissionError):
            self.initialize()
        self.assertEqual(self.schema(), [])
        memory = sqlite3.connect(':memory:')
        try:
            with self.assertRaises(PermissionError):
                _initialize_disabled_rows(memory, self.subject, self.salt, self.verifier)
        finally:
            memory.close()

    def test_unsafe_journal_and_invalid_inputs_deny(self):
        self.db.execute('PRAGMA journal_mode=OFF')
        with self.assertRaises(PermissionError):
            self.initialize()
        self.db.execute('PRAGMA journal_mode=DELETE')
        for subject, salt, verifier in [('', self.salt, self.verifier),
                                        (self.subject, b'', self.verifier),
                                        (self.subject, self.salt, bytearray(32))]:
            with self.subTest(subject=subject, salt_length=len(salt)):
                with self.assertRaises(PermissionError):
                    _initialize_disabled_rows(self.db, subject, salt, verifier)
        self.assertEqual(self.schema(), [])
