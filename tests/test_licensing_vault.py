import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from nexus_exchange.licensing import empty, import_candidates
from nexus_exchange.licensing_vault import LicensingVault


def fixture():
    return import_candidates(empty(), dict(version=1, opportunities=[], credentials=[dict(
        id='sample', entity='fixture-business', category='government', jurisdiction='us',
        qualification='fixture-registration', reference='PRIVATE-FIXTURE-123',
        source='https://example.invalid/registration', starts='2026-01-01', expires='2027-01-01')]))


class LicensingVaultTests(unittest.TestCase):
    def test_missing_and_protected_fixture_roundtrip(self):
        with TemporaryDirectory() as folder:
            vault = LicensingVault(folder)
            self.assertEqual(vault.load(), empty())
            # Reversible fixture only: exercises the real vault I/O, not cryptography.
            with patch('nexus_exchange.account_vault._crypt', side_effect=lambda b, _: bytes(x ^ 0xA5 for x in b)):
                vault.save(fixture())
                path = Path(folder) / 'authority-licensing.dpapi'
                self.assertNotIn(b'PRIVATE-FIXTURE-123', path.read_bytes())
                self.assertEqual(vault.load(), fixture())
                self.assertEqual(list(Path(folder).iterdir()), [path])
                with self.assertRaises(ValueError):
                    vault.save({'version': 1})
                self.assertEqual(vault.load(), fixture())

    @unittest.skipUnless(os.name == 'nt', 'Requires native Windows DPAPI')
    def test_native_protected_roundtrip(self):
        with TemporaryDirectory() as folder:
            vault = LicensingVault(folder)
            vault.save(fixture())
            self.assertNotIn(b'PRIVATE-FIXTURE-123', vault.path('licensing').read_bytes())
            self.assertEqual(vault.load(), fixture())

    @unittest.skipIf(os.name == 'nt', 'Non-Windows fail-closed check')
    def test_no_plaintext_fallback(self):
        with TemporaryDirectory() as folder:
            vault = LicensingVault(folder)
            with self.assertRaises(OSError):
                vault.save(fixture())
            self.assertEqual(list(Path(folder).iterdir()), [])
