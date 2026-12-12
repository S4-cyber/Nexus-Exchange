import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from concurrent.futures import ThreadPoolExecutor

from nexus_exchange.owner_passphrase import OwnerPassphraseStore


@contextmanager
def _fixture_connection(path):
    """Commit or roll back, then close before Windows removes the fixture."""
    with closing(sqlite3.connect(path)) as db, db:
        yield db


class OwnerPassphraseTests(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'passphrase.sqlite3'
        self.subject = 'a' * 32
        self.password = 'synthetic fixture passphrase Ω 0123456789'
        self.store = OwnerPassphraseStore(self.path)

    def enroll(self):
        self.store.initialize(self.subject, self.password)

    def test_missing_and_duplicate_enrollment(self):
        with self.assertRaises(PermissionError):
            self.store.verify(self.subject, self.password)
        self.assertFalse(self.path.exists())
        self.enroll()
        with self.assertRaises(PermissionError):
            self.store.initialize(self.subject, 'different synthetic phrase')
        self.assertIsNone(self.store.verify(self.subject, self.password))

    def test_password_not_stored_and_random_salts(self):
        self.enroll()
        other = self.path.with_name('other.sqlite3')
        OwnerPassphraseStore(other).initialize(self.subject, self.password)
        def values(path):
            with _fixture_connection(path) as db:
                return db.execute('SELECT salt, verifier FROM owner_passphrase').fetchone()
        first, second = values(self.path), values(other)
        self.assertEqual(tuple(map(len, first)), (32, 32))
        self.assertNotEqual(first[0], second[0])
        self.assertNotEqual(first[1], second[1])
        self.assertNotIn(self.password.encode(), self.path.read_bytes())

    def test_failures_persist_and_success_resets(self):
        self.enroll()
        wrong = 'wrong synthetic passphrase'
        for _ in range(2):
            with self.assertRaises(PermissionError):
                OwnerPassphraseStore(self.path).verify(self.subject, wrong)
        self.store.verify(self.subject, self.password)
        for _ in range(3):
            with self.assertRaises(PermissionError):
                OwnerPassphraseStore(self.path).verify(self.subject, wrong)
        with self.assertRaises(PermissionError):
            OwnerPassphraseStore(self.path).verify(self.subject, self.password)
        with _fixture_connection(self.path) as db:
            self.assertEqual(db.execute('SELECT failures FROM owner_passphrase').fetchone(), (3,))

    def test_competing_failures_do_not_lose_attempts(self):
        self.enroll()
        def attempt(_):
            with self.assertRaises(PermissionError):
                OwnerPassphraseStore(self.path).verify(self.subject, 'wrong synthetic passphrase')
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(attempt, range(3)))
        with self.assertRaises(PermissionError):
            self.store.verify(self.subject, self.password)
        with _fixture_connection(self.path) as db:
            self.assertEqual(db.execute('SELECT failures FROM owner_passphrase').fetchone(), (3,))

    def test_invalid_input_and_wrong_subject_deny(self):
        for bad in (None, 'short', 'x'*257, 'x'*15+'\ud800'):
            with self.subTest(bad=repr(bad)), self.assertRaises(PermissionError):
                self.store.initialize(self.subject, bad)
        self.assertFalse(self.path.exists())
        self.enroll()
        with self.assertRaises(PermissionError):
            self.store.verify('b'*32, self.password)
        self.store.verify(self.subject, self.password)

    def test_malformed_state_and_unexpected_schema_deny(self):
        self.enroll()
        with _fixture_connection(self.path) as db:
            db.execute('UPDATE owner_passphrase SET verifier=?', ('x'*32,))
        with self.assertRaises(PermissionError):
            self.store.verify(self.subject, self.password)
        with _fixture_connection(self.path) as db:
            db.execute('CREATE TABLE unexpected (x)')
        with self.assertRaises(PermissionError):
            self.store.verify(self.subject, self.password)

    def test_fixture_connections_close_on_success_and_rollback(self):
        with _fixture_connection(self.path) as db:
            db.execute('CREATE TABLE fixture (value INTEGER)')
            db.execute('INSERT INTO fixture VALUES (1)')
        with self.assertRaises(sqlite3.ProgrammingError):
            db.execute('SELECT 1')
        with self.assertRaisesRegex(RuntimeError, 'fixture rollback'):
            with _fixture_connection(self.path) as failed:
                failed.execute('INSERT INTO fixture VALUES (2)')
                raise RuntimeError('fixture rollback')
        with self.assertRaises(sqlite3.ProgrammingError):
            failed.execute('SELECT 1')
        with _fixture_connection(self.path) as check:
            self.assertEqual(check.execute('SELECT value FROM fixture').fetchall(), [(1,)])
        self.path.unlink()
        self.assertFalse(self.path.exists())
