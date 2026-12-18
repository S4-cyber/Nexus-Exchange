import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor

from nexus_exchange.owner_passphrase import OwnerPassphraseStore
from nexus_exchange.owner_authorization_epoch import OwnerAuthorizationEpoch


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

    def enabled_epoch(self):
        path = self.path.with_name('epoch.sqlite3')
        epoch = OwnerAuthorizationEpoch(path)
        epoch.initialize(self.subject)
        epoch.change(self.subject, expected=1, enabled=True)
        self.enroll()
        return epoch, path

    def replace_identical_store(self, path):
        replacement = path.with_suffix('.replacement')
        replacement.write_bytes(path.read_bytes())
        before = path.stat()
        os.replace(replacement, path)
        after = path.stat()
        self.assertNotEqual((before.st_dev, before.st_ino),
                            (after.st_dev, after.st_ino))

    def test_verify_for_epoch_unchanged_stores(self):
        epoch, _ = self.enabled_epoch()
        self.assertEqual(self.store.verify_for_epoch(epoch, self.subject, self.password), 2)

    def test_verify_for_epoch_initial_role_read_replacement_denies_before_verification(self):
        epoch, role_path = self.enabled_epoch()
        current = epoch.current
        for path in (role_path, self.path):
            def replace_after_read(subject):
                result = current(subject)
                self.replace_identical_store(path)
                return result

            with self.subTest(path=path.name), \
                    patch.object(epoch, 'current', side_effect=replace_after_read), \
                    patch.object(self.store, 'verify') as verify:
                with self.assertRaises(PermissionError):
                    self.store.verify_for_epoch(epoch, self.subject, self.password)
                verify.assert_not_called()

    def test_verify_for_epoch_replacement_after_secret_check_denies(self):
        epoch, role_path = self.enabled_epoch()
        verify = self.store.verify
        for path in (role_path, self.path):
            def replace_after_verify(subject, phrase):
                verify(subject, phrase)
                self.replace_identical_store(path)

            with self.subTest(path=path.name), \
                    patch.object(self.store, 'verify', side_effect=replace_after_verify):
                with self.assertRaises(PermissionError):
                    self.store.verify_for_epoch(epoch, self.subject, self.password)

    def test_verify_for_epoch_final_role_read_replacement_denies(self):
        epoch, role_path = self.enabled_epoch()
        current = epoch.current
        for path in (role_path, self.path):
            calls = []

            def replace_after_read(subject):
                result = current(subject)
                calls.append(1)
                if len(calls) == 2:
                    self.replace_identical_store(path)
                return result

            with self.subTest(path=path.name), \
                    patch.object(epoch, 'current', side_effect=replace_after_read):
                with self.assertRaises(PermissionError):
                    self.store.verify_for_epoch(epoch, self.subject, self.password)
            self.assertEqual(len(calls), 2)
