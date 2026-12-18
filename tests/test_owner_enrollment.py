"""Offline first enrollment must never enable, overwrite or repair owner state."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from nexus_exchange import owner_passphrase as auth
from nexus_exchange.owner_authorization_epoch import OwnerAuthorizationEpoch


class OwnerEnrollmentTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.subject = 'a' * 32
        self.phrase = 'synthetic first enrollment passphrase'
        self.epoch_path = self.root / 'owner-authorization.sqlite3'
        self.credential_path = self.root / 'owner-passphrase.sqlite3'
        self.epoch = OwnerAuthorizationEpoch(self.epoch_path)
        self.store = auth.OwnerPassphraseStore(self.credential_path)

    def enroll(self, subject=None, phrase=None):
        return auth._initialize_disabled_owner(
            self.root, self.subject if subject is None else subject,
            self.phrase if phrase is None else phrase)

    def test_first_enrollment_is_disabled_and_durable(self):
        self.assertIsNone(self.enroll())
        self.assertEqual(self.epoch.current(self.subject), (1, False))
        self.store.verify(self.subject, self.phrase)
        with patch.object(auth, '_derive') as derive:
            with self.assertRaises(PermissionError):
                self.store.verify_for_epoch(self.epoch, self.subject, self.phrase)
            derive.assert_not_called()
        before = (self.epoch_path.read_bytes(), self.credential_path.read_bytes())
        with self.assertRaises(PermissionError):
            self.enroll(phrase='different synthetic passphrase')
        self.assertEqual(before, (self.epoch_path.read_bytes(), self.credential_path.read_bytes()))

    def test_invalid_input_does_not_reserve_storage(self):
        for subject, phrase in [('bad', self.phrase), (self.subject, 'short'),
                                (self.subject, 'x'*15+'\ud800')]:
            with self.subTest(subject=subject), self.assertRaises(PermissionError):
                self.enroll(subject, phrase)
        self.assertEqual(list(self.root.iterdir()), [])
        missing = self.root / 'missing'
        with self.assertRaises(PermissionError):
            auth._initialize_disabled_owner(missing, self.subject, self.phrase)
        self.assertFalse(missing.exists())

    def test_existing_files_and_sidecars_are_never_repaired(self):
        for path in (self.epoch_path, self.credential_path,
                     self.epoch_path.with_name(self.epoch_path.name+'-wal'),
                     self.credential_path.with_name(self.credential_path.name+'-journal')):
            with self.subTest(path=path.name):
                path.write_bytes(b'fixture existing state')
                try:
                    with self.assertRaises(PermissionError):
                        self.enroll()
                    self.assertEqual(list(self.root.iterdir()), [path])
                    self.assertEqual(path.read_bytes(), b'fixture existing state')
                finally:
                    path.unlink()

    def test_interrupted_enrollment_stays_disabled_and_blocks_retry(self):
        with patch.object(auth, '_derive', side_effect=MemoryError):
            with self.assertRaises(PermissionError):
                self.enroll()
        self.assertEqual(self.epoch.current(self.subject), (1, False))
        self.assertFalse(self.credential_path.exists())
        with self.assertRaises(PermissionError):
            self.enroll()
        self.assertEqual(self.epoch.current(self.subject), (1, False))
        self.assertFalse(self.credential_path.exists())

    def test_competing_enrollment_has_exactly_one_winner(self):
        def attempt(subject):
            try:
                self.enroll(subject)
                return subject
            except PermissionError:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, (self.subject, 'b'*32)))
        winners = [item for item in results if item is not None]
        self.assertEqual(len(winners), 1)
        self.assertEqual(self.epoch.current(winners[0]), (1, False))
        self.store.verify(winners[0], self.phrase)
        with self.assertRaises(PermissionError):
            self.epoch.current('b'*32 if winners[0] == self.subject else self.subject)

    def replace_store(self, path):
        replacement = path.with_suffix('.replacement')
        replacement.write_bytes(path.read_bytes())
        before = path.stat()
        os.replace(replacement, path)
        after = path.stat()
        self.assertNotEqual((before.st_dev, before.st_ino),
                            (after.st_dev, after.st_ino))

    def test_epoch_replacement_during_credential_creation_denies(self):
        initialize = auth.OwnerPassphraseStore.initialize

        def replace_after_initialize(store, subject, passphrase):
            initialize(store, subject, passphrase)
            self.replace_store(self.epoch_path)

        with patch.object(auth.OwnerPassphraseStore, 'initialize', replace_after_initialize):
            with self.assertRaises(PermissionError):
                self.enroll()
        self.assertEqual(self.epoch.current(self.subject), (1, False))
        self.assertTrue(self.credential_path.exists())
        with self.assertRaises(PermissionError):
            self.enroll()

    def test_store_replacement_at_final_epoch_read_denies(self):
        current = OwnerAuthorizationEpoch.current
        for name in ('owner-authorization.sqlite3', 'owner-passphrase.sqlite3'):
            with self.subTest(store=name), TemporaryDirectory(dir=self.root) as directory:
                root = Path(directory)

                def replace_after_read(epoch, subject):
                    result = current(epoch, subject)
                    self.replace_store(root / name)
                    return result

                with patch.object(OwnerAuthorizationEpoch, 'current', replace_after_read):
                    with self.assertRaises(PermissionError):
                        auth._initialize_disabled_owner(root, self.subject, self.phrase)
                self.assertEqual(OwnerAuthorizationEpoch(root / 'owner-authorization.sqlite3')
                                 .current(self.subject), (1, False))
                with self.assertRaises(PermissionError):
                    auth._initialize_disabled_owner(root, self.subject, self.phrase)

    def test_credential_disappearance_at_final_epoch_read_denies(self):
        current = OwnerAuthorizationEpoch.current

        def remove_after_read(epoch, subject):
            result = current(epoch, subject)
            self.credential_path.unlink()
            return result

        with patch.object(OwnerAuthorizationEpoch, 'current', remove_after_read):
            with self.assertRaises(PermissionError):
                self.enroll()
        self.assertEqual(self.epoch.current(self.subject), (1, False))
        self.assertFalse(self.credential_path.exists())
        with self.assertRaises(PermissionError):
            self.enroll()
