"""Owned fixtures for authorization-store path preflight, not OS access control."""
from contextlib import closing
from pathlib import Path
import os
import sqlite3
import stat
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from nexus_exchange import owner_authorization_epoch as auth
from nexus_exchange import owner_passphrase as credentials
from nexus_exchange import account_vault as vault


class OwnerEpochStorageTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.directory = self.root / 'private'
        self.directory.mkdir()
        self.path = self.directory / 'epoch.sqlite3'
        self.subject = 'a' * 32
        self.login = 'b' * 32
        self.store = auth.OwnerAuthorizationEpoch(self.path)

    def test_initialize_denies_redirected_parent(self):
        alias = self.root / 'alias'
        try:
            alias.symlink_to(self.directory, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest('directory symlink unavailable')
        with self.assertRaises(PermissionError):
            auth.OwnerAuthorizationEpoch(alias / self.path.name).initialize(self.subject)
        self.assertFalse(self.path.exists())

    def test_initialize_denies_traversal(self):
        with self.assertRaises(PermissionError):
            auth.OwnerAuthorizationEpoch(self.directory / '..' / self.path.name).initialize(self.subject)
        self.assertFalse((self.root / self.path.name).exists())

    def test_initialize_denies_existing_sidecars(self):
        for suffix in ('-journal', '-wal', '-shm'):
            with self.subTest(suffix=suffix):
                sidecar = self.path.with_name(self.path.name + suffix)
                sidecar.write_bytes(b'fixture')
                try:
                    with patch.object(auth.sqlite3, 'connect', side_effect=AssertionError('unexpected SQLite open')):
                        with self.assertRaises(PermissionError):
                            self.store.initialize(self.subject)
                    self.assertFalse(self.path.exists())
                    self.assertEqual(sidecar.read_bytes(), b'fixture')
                finally:
                    sidecar.unlink()

    def test_reopen_denies_redirected_parent(self):
        self.store.initialize(self.subject)
        alias = self.root / 'alias'
        try:
            alias.symlink_to(self.directory, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest('directory symlink unavailable')
        with self.assertRaises(PermissionError):
            auth.OwnerAuthorizationEpoch(alias / self.path.name).current(self.subject)
        self.assertEqual(self.store.current(self.subject), (1, False))

    def test_reopen_denies_multiply_linked_database(self):
        self.store.initialize(self.subject)
        alias = self.root / 'linked.sqlite3'
        try:
            os.link(self.path, alias)
        except (OSError, NotImplementedError):
            self.skipTest('hard link unavailable')
        with self.assertRaises(PermissionError):
            self.store.current(self.subject)
        alias.unlink()
        self.assertEqual(self.store.current(self.subject), (1, False))

    def test_all_operations_deny_reparse_metadata_before_sqlite(self):
        self.store.initialize(self.subject)
        self.store.change(self.subject, expected=1, enabled=True)
        self.store.claim_login(self.subject, expected=2, login=self.login)
        original = Path.lstat
        operations = (
            lambda: self.store.current(self.subject),
            lambda: self.store.change(self.subject, expected=2, enabled=False),
            lambda: self.store.claim_login(self.subject, expected=2, login='c' * 32),
            lambda: self.store.login_is_claimed(self.subject, expected=2, login=self.login),
            lambda: self.store.upgrade_login_claims(self.subject, expected=2),
        )
        paths = [self.directory] + [self.path.with_name(self.path.name + s)
                                    for s in ('', '-journal', '-wal', '-shm')]
        for flagged in paths:
            def metadata(path, *args, **kwargs):
                if path == flagged:
                    mode = stat.S_IFDIR if path == self.directory else stat.S_IFREG
                    return SimpleNamespace(st_mode=mode, st_nlink=1,
                                           st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
                return original(path, *args, **kwargs)

            with patch.object(Path, 'lstat', metadata), patch.object(
                    auth.sqlite3, 'connect', side_effect=AssertionError('unsafe SQLite open')):
                for index, operation in enumerate(operations):
                    with self.subTest(path=flagged.name, operation=index):
                        with self.assertRaises(PermissionError):
                            operation()
        self.assertTrue(self.store.login_is_claimed(self.subject, expected=2, login=self.login))
        self.assertEqual(self.store.change(self.subject, expected=2, enabled=False), 3)
        self.assertEqual(self.store.current(self.subject), (3, False))


class OwnerStoreTransactionObservationTests(TestCase):
    def exercise(self, mode, *, drift_at=None, sidecar=False):
        with TemporaryDirectory() as temp:
            path = Path(temp).resolve() / 'fixture.sqlite3'
            with closing(sqlite3.connect(path)) as db, db:
                db.execute('CREATE TABLE fixture (value INTEGER)')
            if mode == 'epoch-write':
                operation = auth.OwnerAuthorizationEpoch(path)._transaction(write=True)
            elif mode == 'epoch-read':
                operation = auth.OwnerAuthorizationEpoch(path)._transaction(write=False)
            else:
                operation = credentials.OwnerPassphraseStore(path)._write()
            original = vault._storage_descriptor_path_snapshot
            original_lstat = Path.lstat
            observations = []
            entered = []

            def observe(target):
                identity = original(target)
                observations.append(identity)
                if len(observations) == drift_at:
                    dev, ino, kind = identity[-1]
                    return (*identity[:-1], (dev, ino + 1, kind))
                return identity

            def metadata(target, *args, **kwargs):
                if sidecar and entered and target == path.with_name(path.name + '-wal'):
                    return SimpleNamespace(st_mode=stat.S_IFREG, st_nlink=1,
                                           st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
                return original_lstat(target, *args, **kwargs)

            def run():
                with operation as db:
                    entered.append(True)
                    if mode != 'epoch-read':
                        db.execute('INSERT INTO fixture VALUES (1)')
                    else:
                        db.execute('SELECT value FROM fixture').fetchall()

            with patch.object(vault, '_storage_descriptor_path_snapshot', side_effect=observe), patch.object(Path, 'lstat', metadata):
                if drift_at is not None or sidecar:
                    with self.assertRaises(PermissionError):
                        run()
                else:
                    run()
            with closing(sqlite3.connect(path)) as db:
                rows = db.execute('SELECT value FROM fixture').fetchall()
            # The fourth observation follows commit and close. Denial at that
            # boundary cannot undo a committed write; earlier denials roll back.
            committed = drift_at in (None, 4) and not sidecar
            self.assertEqual(rows, [(1,)] if mode != 'epoch-read' and committed else [])
            self.assertEqual(bool(entered), drift_at != 2)
            self.assertEqual(len(observations), drift_at or (2 if sidecar else 4))

    def test_stable_observations_preserve_read_and_write(self):
        for mode in ('epoch-read', 'epoch-write', 'credential-write'):
            with self.subTest(mode=mode):
                self.exercise(mode)

    def test_changed_identity_before_body_denies(self):
        for mode in ('epoch-read', 'epoch-write', 'credential-write'):
            with self.subTest(mode=mode):
                self.exercise(mode, drift_at=2)

    def test_changed_identity_before_commit_denies_and_rolls_back(self):
        for mode in ('epoch-read', 'epoch-write', 'credential-write'):
            with self.subTest(mode=mode):
                self.exercise(mode, drift_at=3)

    def test_changed_identity_after_close_denies_without_undoing_commit(self):
        for mode in ('epoch-read', 'epoch-write', 'credential-write'):
            with self.subTest(mode=mode):
                self.exercise(mode, drift_at=4)

    def test_new_unsafe_sidecar_denies_and_rolls_back(self):
        for mode in ('epoch-read', 'epoch-write', 'credential-write'):
            with self.subTest(mode=mode):
                self.exercise(mode, sidecar=True)


class OwnerEpochReadOnlyTests(TestCase):
    def test_read_connection_denies_mutation_even_if_query_only_disabled(self):
        for disable_query_only in (False, True):
            with self.subTest(disable_query_only=disable_query_only), TemporaryDirectory() as temp:
                path = Path(temp).resolve() / 'fixture.sqlite3'
                with closing(sqlite3.connect(path)) as db, db:
                    db.execute('CREATE TABLE fixture (value INTEGER)')
                    db.execute('INSERT INTO fixture VALUES (1)')
                store = auth.OwnerAuthorizationEpoch(path)
                with self.assertRaises(PermissionError):
                    with store._transaction(write=False) as db:
                        self.assertEqual(db.execute('SELECT value FROM fixture').fetchall(), [(1,)])
                        if disable_query_only:
                            db.execute('PRAGMA query_only=OFF')
                        db.execute('UPDATE main.fixture SET value=2')
                with store._transaction(write=False) as db:
                    self.assertEqual(db.execute('SELECT value FROM fixture').fetchall(), [(1,)])

    def test_read_query_only_and_write_transaction_preserved(self):
        with TemporaryDirectory() as temp:
            path = Path(temp).resolve() / 'fixture.sqlite3'
            with closing(sqlite3.connect(path)) as db, db:
                db.execute('CREATE TABLE fixture (value INTEGER)')
            store = auth.OwnerAuthorizationEpoch(path)
            with store._transaction(write=False) as db:
                self.assertEqual(db.execute('PRAGMA query_only').fetchone(), (1,))
            with store._transaction(write=True) as db:
                self.assertEqual(db.execute('PRAGMA query_only').fetchone(), (0,))
                db.execute('INSERT INTO fixture VALUES (7)')
            with store._transaction(write=False) as db:
                self.assertEqual(db.execute('SELECT value FROM fixture').fetchall(), [(7,)])
