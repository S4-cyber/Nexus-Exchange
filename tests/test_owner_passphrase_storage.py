"""Credential store path preflight; no claim of race-proof filesystem access."""
from pathlib import Path
import os
import stat
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from nexus_exchange import owner_passphrase as auth


class OwnerPassphraseStorageTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.directory = self.root / 'private'
        self.directory.mkdir()
        self.path = self.directory / 'credential.sqlite3'
        self.subject = 'a' * 32
        self.secret = 'synthetic storage passphrase'
        self.store = auth.OwnerPassphraseStore(self.path)

    def test_direct_initialize_rejects_redirected_parent(self):
        alias = self.root / 'alias'
        try:
            alias.symlink_to(self.directory, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest('directory symlink unavailable')
        with self.assertRaises(PermissionError):
            auth.OwnerPassphraseStore(alias / self.path.name).initialize(self.subject, self.secret)
        self.assertFalse(self.path.exists())

    def test_verify_rejects_redirected_parent(self):
        self.store.initialize(self.subject, self.secret)
        alias = self.root / 'alias'
        try:
            alias.symlink_to(self.directory, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest('directory symlink unavailable')
        with self.assertRaises(PermissionError):
            auth.OwnerPassphraseStore(alias / self.path.name).verify(self.subject, self.secret)
        self.store.verify(self.subject, self.secret)

    def test_verify_rejects_multiply_linked_database(self):
        self.store.initialize(self.subject, self.secret)
        alias = self.root / 'linked.sqlite3'
        try:
            os.link(self.path, alias)
        except (OSError, NotImplementedError):
            self.skipTest('hard link unavailable')
        with self.assertRaises(PermissionError):
            self.store.verify(self.subject, self.secret)
        alias.unlink()
        self.store.verify(self.subject, self.secret)

    def test_direct_initialize_rejects_existing_sidecars(self):
        for suffix in ('-journal', '-wal', '-shm'):
            with self.subTest(suffix=suffix):
                sidecar = self.path.with_name(self.path.name + suffix)
                sidecar.write_bytes(b'fixture')
                try:
                    with patch.object(auth, '_derive', side_effect=AssertionError('preflight must precede derivation')):
                        with self.assertRaises(PermissionError):
                            self.store.initialize(self.subject, self.secret)
                    self.assertFalse(self.path.exists())
                    self.assertEqual(sidecar.read_bytes(), b'fixture')
                finally:
                    sidecar.unlink()

    def test_verify_rejects_sidecar_reparse_metadata_before_sqlite(self):
        self.store.initialize(self.subject, self.secret)
        original = Path.lstat
        for suffix in ('-journal', '-wal', '-shm', ''):
            with self.subTest(suffix=suffix):
                flagged = self.path.with_name(self.path.name + suffix)

                def metadata(path, *args, **kwargs):
                    if path == flagged:
                        return SimpleNamespace(st_mode=stat.S_IFREG, st_nlink=1,
                                               st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
                    return original(path, *args, **kwargs)

                with patch.object(Path, 'lstat', metadata), patch.object(
                        auth.sqlite3, 'connect', side_effect=AssertionError('unsafe SQLite open')):
                    with self.assertRaises(PermissionError):
                        self.store.verify(self.subject, self.secret)
        self.store.verify(self.subject, self.secret)
