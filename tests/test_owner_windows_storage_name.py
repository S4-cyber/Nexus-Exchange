"""Offline Windows lexical path policy; no network or device access."""
import os
from pathlib import Path, PureWindowsPath
from unittest import TestCase, skipUnless
from unittest.mock import patch

from nexus_exchange import owner_authorization_epoch as auth


class OwnerWindowsStorageNameTests(TestCase):
    def test_regular_drive_paths(self):
        for name in (r'C:\Users\owner\private\epoch.sqlite3',
                     r'd:\Data Space\a.b\owner-passphrase.sqlite3'):
            with self.subTest(name=name):
                auth._check_windows_storage_name(PureWindowsPath(name))

    def test_unc_and_namespace_paths(self):
        for name in (r'\\server\share\epoch.sqlite3',
                     r'\\?\C:\private\epoch.sqlite3',
                     r'\\.\C:\private\epoch.sqlite3',
                     r'C:relative.sqlite3', r'\rooted.sqlite3'):
            with self.subTest(name=name), self.assertRaises(PermissionError):
                auth._check_windows_storage_name(PureWindowsPath(name))

    def test_ambiguous_component_names(self):
        for component in ('a:stream', 'a.', 'a ', ' a', 'NUL.sqlite3', 'COM1',
                          'LPT\u00b2.txt', 'CONIN$', 'PRN .txt', 'a?b', 'a\x01b', '..'):
            for name in (r'C:\private' + '\\' + component,
                         r'C:\private' + '\\' + component + r'\epoch.sqlite3'):
                with self.subTest(name=name), self.assertRaises(PermissionError):
                    auth._check_windows_storage_name(PureWindowsPath(name))

    @skipUnless(os.name == 'nt', 'native Windows path integration')
    def test_both_stores_reject_before_filesystem_access(self):
        from nexus_exchange import owner_passphrase as credential

        for name in (r'\\server\share\epoch.sqlite3', r'C:\private\epoch.sqlite3:stream'):
            path = Path(name)
            for check in (auth._check_epoch_path, credential._check_credential_path):
                with self.subTest(name=name, check=check.__name__), patch.object(
                        Path, 'lstat', side_effect=AssertionError('unexpected filesystem access')):
                    for creating in (True, False):
                        with self.assertRaises(PermissionError):
                            check(path, creating=creating)

    @skipUnless(os.name == 'nt', 'native Windows path integration')
    def test_enrollment_rejects_unc_before_filesystem_access(self):
        from nexus_exchange import owner_passphrase as credential

        with patch.object(Path, 'lstat', side_effect=AssertionError('unexpected filesystem access')):
            with self.assertRaises(PermissionError):
                credential._initialize_disabled_owner(
                    Path(r'\\server\share\private'), 'a' * 32, 'synthetic passphrase')
