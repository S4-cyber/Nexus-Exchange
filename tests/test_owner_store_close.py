"""Regression: observed replacement on SQLite connection close denies success."""
import os
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from nexus_exchange.owner_authorization_epoch import OwnerAuthorizationEpoch
from nexus_exchange.owner_passphrase import OwnerPassphraseStore


class OwnerStoreCloseTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.subject = 'a' * 32
        self.phrase = 'synthetic fixture passphrase for close test'

    def replace_on_committed_close(self, path):
        connect = sqlite3.connect
        testcase = self

        class ReplacingConnection(sqlite3.Connection):
            committed = False

            def commit(self):
                super().commit()
                self.committed = True

            def close(self):
                super().close()
                if self.committed:
                    self.committed = False
                    replacement = path.with_suffix('.replacement')
                    replacement.write_bytes(path.read_bytes())
                    before = path.stat()
                    os.replace(replacement, path)
                    after = path.stat()
                    testcase.assertNotEqual((before.st_dev, before.st_ino),
                                            (after.st_dev, after.st_ino))

        return patch.object(sqlite3, 'connect',
                            side_effect=lambda *args, **kwargs: connect(
                                *args, factory=ReplacingConnection, **kwargs))

    def test_role_read_denies_replacement_after_close(self):
        path = self.root / 'epoch.sqlite3'
        epoch = OwnerAuthorizationEpoch(path)
        epoch.initialize(self.subject)
        with self.replace_on_committed_close(path), self.assertRaises(PermissionError):
            epoch.current(self.subject)
        self.assertEqual(epoch.current(self.subject), (1, False))

    def test_role_write_denies_replacement_after_close_without_retry(self):
        path = self.root / 'epoch.sqlite3'
        epoch = OwnerAuthorizationEpoch(path)
        epoch.initialize(self.subject)
        with self.replace_on_committed_close(path), self.assertRaises(PermissionError):
            epoch.change(self.subject, expected=1, enabled=True)
        # The transaction may have committed despite the denied return.
        # Do not assume rollback or retry a generation automatically.
        self.assertEqual(epoch.current(self.subject), (2, True))
        with self.assertRaises(PermissionError):
            epoch.change(self.subject, expected=1, enabled=True)

    def test_passphrase_denies_replacement_after_close(self):
        path = self.root / 'credential.sqlite3'
        store = OwnerPassphraseStore(path)
        store.initialize(self.subject, self.phrase)
        with self.replace_on_committed_close(path), self.assertRaises(PermissionError):
            store.verify(self.subject, self.phrase)
        self.assertIsNone(store.verify(self.subject, self.phrase))
