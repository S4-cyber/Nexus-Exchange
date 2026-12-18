"""Generation-bound verification against real local credential and role stores."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from nexus_exchange import owner_passphrase
from nexus_exchange.owner_authorization_epoch import OwnerAuthorizationEpoch
from nexus_exchange.owner_passphrase import OwnerPassphraseStore


class OwnerPassphraseEpochTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.subject = 'a' * 32
        self.phrase = 'synthetic fixture passphrase 0123456789'
        self.store = OwnerPassphraseStore(root / 'phrase.sqlite3')
        self.epoch = OwnerAuthorizationEpoch(root / 'role.sqlite3')
        self.store.initialize(self.subject, self.phrase)
        self.epoch.initialize(self.subject)

    def enable(self):
        return self.epoch.change(self.subject, expected=1, enabled=True)

    def verify(self, phrase=None):
        return self.store.verify_for_epoch(self.epoch, self.subject,
                                           self.phrase if phrase is None else phrase)

    def test_correct_phrase_returns_only_current_generation(self):
        generation = self.enable()
        self.assertEqual(self.verify(), generation)
        self.assertIsNone(self.store.verify(self.subject, self.phrase))
        self.assertEqual(self.epoch.current(self.subject), (generation, True))

    def test_disabled_missing_and_wrong_subject_deny_before_kdf(self):
        with patch.object(owner_passphrase, '_derive') as derive:
            with self.assertRaises(PermissionError):
                self.verify()
            self.enable()
            with self.assertRaises(PermissionError):
                self.store.verify_for_epoch(self.epoch, 'b' * 32, self.phrase)
            with self.assertRaises(PermissionError):
                self.store.verify_for_epoch(OwnerAuthorizationEpoch(self.epoch._path.with_name('missing.sqlite3')),
                                            self.subject, self.phrase)
            derive.assert_not_called()

    def test_wrong_phrase_retains_durable_attempt_limit(self):
        self.enable()
        for _ in range(3):
            with self.assertRaises(PermissionError):
                self.verify('wrong synthetic passphrase')
        with self.assertRaises(PermissionError):
            self.verify()
        with closing(sqlite3.connect(self.store._path)) as db:
            self.assertEqual(db.execute('SELECT failures FROM owner_passphrase').fetchone(), (3,))

    def test_revoke_and_reenable_during_verification_denies_old_generation(self):
        generation = self.enable()
        original = owner_passphrase._derive

        def derive(secret, salt):
            result = original(secret, salt)
            revoked = self.epoch.change(self.subject, expected=generation, enabled=False)
            self.epoch.change(self.subject, expected=revoked, enabled=True)
            return result

        with patch.object(owner_passphrase, '_derive', side_effect=derive):
            with self.assertRaises(PermissionError):
                self.verify()
        self.assertEqual(self.verify(), generation + 2)

    def test_fake_epoch_is_not_trusted(self):
        class FakeEpoch:
            def current(self, subject):
                return (2, True)

        with patch.object(owner_passphrase, '_derive') as derive:
            with self.assertRaises(PermissionError):
                self.store.verify_for_epoch(FakeEpoch(), self.subject, self.phrase)
            derive.assert_not_called()
