from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from nexus_exchange.sam_registration_key import RegistrationKeyVault


def fixture_protect(data, encrypt):
    # Reversible fixture only, not encryption; native DPAPI tested separately.
    if encrypt:
        return b'fixture:' + data[::-1]
    if not data.startswith(b'fixture:'):
        raise OSError('synthetic unlock failure')
    return data[8:][::-1]


class KeyTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.vault = RegistrationKeyVault(self.directory)
        protector = patch('nexus_exchange.sam_registration_key._crypt', side_effect=fixture_protect)
        self.protect = protector.start()
        self.addCleanup(protector.stop)

    def test_explicit_provision_and_stable_restart(self):
        with self.assertRaises(PermissionError):
            self.vault.initialize()
        self.protect.assert_not_called()
        self.vault.initialize(approved=True)
        key = self.vault.load()
        self.assertEqual(len(key), 32)
        self.assertEqual(key, RegistrationKeyVault(self.directory).load())
        self.assertNotIn(key, self.vault.path.read_bytes())
        with self.assertRaises(FileExistsError):
            self.vault.initialize(approved=True)
        self.assertEqual(key, self.vault.load())

    def test_missing_key_never_created_by_load(self):
        with self.assertRaises(FileNotFoundError):
            self.vault.load()
        self.protect.assert_not_called()
        self.assertFalse(self.vault.path.exists())

    def test_existing_ledger_or_sidecar_blocks_provision(self):
        for suffix in ('', '-journal', '-wal', '-shm'):
            path = self.directory / ('sam-registration-budget.sqlite3' + suffix)
            path.touch()
            with self.assertRaises(PermissionError):
                self.vault.initialize(approved=True)
            self.assertFalse(self.vault.path.exists())
            path.unlink()
        self.protect.assert_not_called()

    def test_wrong_envelope_empty_or_corrupt_blocks(self):
        for data in (b'', b'invalid', fixture_protect(b'wrong-domain'+b'x'*32, True),
                     fixture_protect(b'nexus.sam-registration-binding.v1\0'+b'x'*31, True)):
            self.vault.path.write_bytes(data)
            with self.assertRaises((OSError, ValueError)):
                self.vault.load()
            with self.assertRaises(FileExistsError):
                self.vault.initialize(approved=True)
            self.assertEqual(self.vault.path.read_bytes(), data)

    def test_protection_failure_leaves_no_plaintext(self):
        self.protect.side_effect = OSError('synthetic protection error')
        with self.assertRaises(OSError):
            self.vault.initialize(approved=True)
        self.assertFalse(self.vault.path.exists())

    def test_failed_sync_leaves_unreplaceable_record(self):
        with patch('nexus_exchange.sam_registration_key.os.fsync', side_effect=OSError):
            with self.assertRaises(OSError):
                self.vault.initialize(approved=True)
        self.assertTrue(self.vault.path.exists())
        with self.assertRaises(FileExistsError):
            self.vault.initialize(approved=True)

    def test_concurrent_initialization_one_winner(self):
        def attempt(_):
            try:
                RegistrationKeyVault(self.directory).initialize(approved=True)
                return True
            except FileExistsError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(attempt, range(2))), 1)
        self.assertEqual(len(self.vault.load()), 32)

    def test_nonordinary_directory_blocks(self):
        other = self.directory / 'not-directory'
        other.touch()
        with self.assertRaises((OSError, ValueError)):
            RegistrationKeyVault(other).initialize(approved=True)
        self.protect.assert_not_called()


class PlatformProtectionTests(unittest.TestCase):
    def test_native_dpapi_or_explicit_platform_refusal(self):
        with TemporaryDirectory() as folder:
            vault = RegistrationKeyVault(folder)
            if os.name == 'nt':
                vault.initialize(approved=True)
                key = vault.load()
                self.assertEqual(len(key), 32)
                self.assertEqual(key, RegistrationKeyVault(folder).load())
                self.assertNotIn(key, vault.path.read_bytes())
            else:
                with self.assertRaises(OSError):
                    vault.initialize(approved=True)
                self.assertFalse(vault.path.exists())


if __name__ == '__main__':
    unittest.main()
