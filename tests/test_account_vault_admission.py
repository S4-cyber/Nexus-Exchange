import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from nexus_exchange import account_vault as v


class VaultAdmissionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.vault = v.AccountVault(self.root)
        self.path = self.vault.path('sam')
        self.crypt = patch.object(v, '_crypt', return_value=b'{"kind":"sam","value":{"key":"fixture"}}')
        self.crypt = self.crypt.start()
        self.addCleanup(patch.stopall)

    def test_missing_and_existing(self):
        self.assertIsNone(self.vault.load('sam'))
        self.crypt.assert_not_called()
        self.path.write_bytes(b'fixture-ciphertext')
        self.assertEqual(self.vault.load('sam'), {'key': 'fixture'})
        self.crypt.assert_called_once_with(b'fixture-ciphertext', False)

    def test_symlink_rejected_before_decrypt(self):
        other = self.root / 'outside'
        other.write_bytes(b'fixture')
        try:
            self.path.symlink_to(other)
        except (OSError, NotImplementedError):
            self.skipTest('symlink unavailable')
        with self.assertRaises(ValueError):
            self.vault.load('sam')
        self.crypt.assert_not_called()

    def test_windows_reparse_metadata_rejected(self):
        self.path.write_bytes(b'fixture')
        info = self.path.lstat()
        fake = SimpleNamespace(st_mode=info.st_mode, st_size=info.st_size,
                               st_file_attributes=v.stat.FILE_ATTRIBUTE_REPARSE_POINT)
        with patch.object(Path, 'lstat', return_value=fake):
            with self.assertRaises(ValueError):
                self.vault.load('sam')
        self.crypt.assert_not_called()

    def test_path_identity_replacement_rejected(self):
        self.path.write_bytes(b'fixture')
        replacement = self.root / 'replacement'
        replacement.write_bytes(b'fixture')
        initial = self.path.lstat()
        changed = replacement.lstat()
        if not initial.st_ino or not changed.st_ino or initial.st_ino == changed.st_ino:
            self.skipTest('distinct file IDs unavailable')
        with patch.object(Path, 'lstat', side_effect=[initial, changed]):
            with self.assertRaises(ValueError):
                self.vault.load('sam')
        self.crypt.assert_not_called()

    def test_empty_and_oversized_rejected_before_decrypt(self):
        for raw in (b'', b'x' * 65537):
            with self.subTest(size=len(raw)):
                self.path.write_bytes(raw)
                with self.assertRaises(ValueError):
                    self.vault.load('sam')
        self.crypt.assert_not_called()

    def test_invalid_plaintext_envelope_is_sanitized(self):
        self.path.write_bytes(b'fixture')
        for raw in (b'[]', b'{"kind":"sam","value":{},"value":{}}',
                    b'{"kind":"sam","value":{"key":NaN}}',
                    b'{"kind":"sam","value":{},"unexpected":"private-fixture"}',
                    b'{"kind":"sam","value":{"key":"private-fixture"',
                    b'{"kind":"bank","value":{}}'):
            self.crypt.return_value = raw
            with self.subTest(raw=raw), self.assertRaises(ValueError) as err:
                self.vault.load('sam')
            self.assertNotIn('private-fixture', str(err.exception))

    def test_wrong_value_type_rejected_before_encrypt(self):
        with self.assertRaises(ValueError):
            self.vault.save('sam', ['fixture'])
        self.crypt.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_ciphertext_size_rejected_before_write(self):
        self.path.write_bytes(b'old-ciphertext')
        self.crypt.return_value = b'x' * 65537
        with self.assertRaises(ValueError):
            self.vault.save('sam', {'key': 'fixture'})
        self.assertEqual(self.path.read_bytes(), b'old-ciphertext')

    def test_legacy_record_save_and_forget(self):
        self.crypt.return_value = b'protected-fixture'
        self.vault.save('sam', {'key': 'fixture'})
        self.assertEqual(self.path.read_bytes(), b'protected-fixture')
        self.assertEqual(json.loads(self.crypt.call_args.args[0]),
                         {'kind': 'sam', 'value': {'key': 'fixture'}})
        self.vault.forget('sam')
        self.assertFalse(self.path.exists())
