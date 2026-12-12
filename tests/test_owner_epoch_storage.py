"""Owned fixtures for authorization-store path preflight, not OS access control."""
from pathlib import Path
import os
import stat
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from nexus_exchange import owner_authorization_epoch as auth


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
