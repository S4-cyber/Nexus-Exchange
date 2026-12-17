"""Owned synthetic data: exercise publication and cleanup, not native encryption."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from nexus_exchange.account_vault import AccountVault


class VaultPublicationPermitTests(unittest.TestCase):
    def test_denial_after_staging_preserves_existing_record(self):
        with TemporaryDirectory() as directory:
            vault = AccountVault(directory)
            target = vault.path('sam')
            target.write_bytes(b'original owned fixture')
            def deny():
                self.assertEqual(target.read_bytes(), b'original owned fixture')
                staged = [p for p in Path(directory).iterdir() if p != target]
                self.assertEqual(len(staged), 1)
                self.assertEqual(staged[0].read_bytes(), b'protected fixture')
                raise PermissionError('local permit withdrawn')
            with patch('nexus_exchange.account_vault._crypt', return_value=b'protected fixture'):
                with self.assertRaises(PermissionError):
                    vault.save('sam', {'fixture': True}, before_replace=deny)
            self.assertEqual(target.read_bytes(), b'original owned fixture')
            self.assertEqual(list(Path(directory).iterdir()), [target])

    def test_denial_before_first_publication_leaves_no_record(self):
        with TemporaryDirectory() as directory:
            vault = AccountVault(directory)
            halted = Event()
            def protect(raw, encrypt):
                halted.set()
                return b'protected fixture'
            def permit():
                if halted.is_set():
                    raise PermissionError('local permit withdrawn')
            with patch('nexus_exchange.account_vault._crypt', side_effect=protect):
                with self.assertRaises(PermissionError):
                    vault.save('sam', {'fixture': True}, before_replace=permit)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_allowed_publication_and_legacy_save_remain_compatible(self):
        with TemporaryDirectory() as directory:
            vault = AccountVault(directory)
            observed = []
            def permit():
                observed.append(vault.path('sam').read_bytes())
            with patch('nexus_exchange.account_vault._crypt', side_effect=[b'first', b'second']):
                vault.save('sam', {'fixture': 1})
                vault.save('sam', {'fixture': 2}, before_replace=permit)
            self.assertEqual(observed, [b'first'])
            self.assertEqual(vault.path('sam').read_bytes(), b'second')
            self.assertEqual(list(Path(directory).iterdir()), [vault.path('sam')])

    def test_invalid_permit_rejected_without_staging(self):
        with TemporaryDirectory() as directory:
            vault = AccountVault(directory)
            with patch('nexus_exchange.account_vault._crypt', return_value=b'fixture'):
                with self.assertRaises(ValueError):
                    vault.save('sam', {'fixture': True}, before_replace=False)
            self.assertEqual(list(Path(directory).iterdir()), [])
