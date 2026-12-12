"""Offline Win32 drive classification and native storage preflight tests."""
import os
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from nexus_exchange import account_vault as vault
from nexus_exchange import owner_authorization_epoch as auth


class OwnerWindowsFixedDriveTests(TestCase):
    def test_only_fixed_drive_type_is_admitted(self):
        for kind in (0, 1, 2, 3, 4, 5, 6, 7, 4294967295, True, None):
            with self.subTest(kind=kind):
                query = Mock(return_value=kind)
                with patch.object(vault.os, 'name', 'nt'), patch.object(
                        vault.ctypes, 'WinDLL', create=True,
                        return_value=SimpleNamespace(GetDriveTypeW=query)) as dll, patch.object(
                            vault, '_require_windows_acl_volume') as volume:
                    if type(kind) is int and kind == 3:
                        self.assertIsNone(vault._require_windows_fixed_drive('C:\\'))
                    else:
                        with self.assertRaises(PermissionError):
                            vault._require_windows_fixed_drive('C:\\')
                    dll.assert_called_once_with('kernel32.dll', winmode=0x800)
                    query.assert_called_once_with('C:\\')
                    self.assertEqual(query.argtypes, [vault.wintypes.LPCWSTR])
                    self.assertIs(query.restype, vault.wintypes.UINT)
                    if type(kind) is int and kind == 3:
                        volume.assert_called_once_with('C:\\')
                    else:
                        volume.assert_not_called()

    def test_invalid_roots_and_non_windows_never_load_dll(self):
        with patch.object(vault.ctypes, 'WinDLL', create=True) as dll:
            with patch.object(vault.os, 'name', 'nt'):
                for root in (None, '', 'C:', 'C:\\folder', 'C:/', '\\\\server\\share\\', 3):
                    with self.subTest(root=root), self.assertRaises(PermissionError):
                        vault._require_windows_fixed_drive(root)
            with patch.object(vault.os, 'name', 'posix'), self.assertRaises(PermissionError):
                vault._require_windows_fixed_drive('C:\\')
            dll.assert_not_called()

    def test_native_query_failure_denies(self):
        with patch.object(vault.os, 'name', 'nt'):
            for error in (OSError('fixture'), AttributeError('fixture'), TypeError('fixture')):
                with self.subTest(error=type(error).__name__), patch.object(
                        vault.ctypes, 'WinDLL', create=True, side_effect=error):
                    with self.assertRaises(PermissionError):
                        vault._require_windows_fixed_drive('D:\\')
            query = Mock(side_effect=OSError('fixture'))
            with patch.object(vault.ctypes, 'WinDLL', create=True,
                              return_value=SimpleNamespace(GetDriveTypeW=query)):
                with self.assertRaises(PermissionError):
                    vault._require_windows_fixed_drive('D:\\')

    def test_lexical_policy_precedes_native_query(self):
        with patch.object(vault, '_require_windows_fixed_drive') as native:
            for name in (r'\\server\share\a.db', r'C:\private\NUL.db', r'C:\private\a.db:stream'):
                with self.subTest(name=name), self.assertRaises(PermissionError):
                    auth._check_windows_fixed_storage(PureWindowsPath(name))
            native.assert_not_called()
            auth._check_windows_fixed_storage(PureWindowsPath(r'D:\private\a.db'))
            native.assert_called_once_with('D:\\')

    @skipUnless(os.name == 'nt', 'native Windows drive classification')
    def test_native_fixed_drive_query(self):
        with TemporaryDirectory() as raw:
            root = Path(raw).absolute()
            self.assertIsNone(vault._require_windows_fixed_drive(root.anchor))

    @skipUnless(os.name == 'nt', 'native Windows storage preflight')
    def test_all_storage_entrypoints_deny_before_filesystem_inspection(self):
        from nexus_exchange import owner_passphrase as credential

        with TemporaryDirectory() as raw:
            root = Path(raw).absolute()
            with patch.object(vault, '_require_windows_fixed_drive',
                              side_effect=PermissionError('fixture')) as native, patch.object(
                    Path, 'lstat', side_effect=AssertionError('unexpected filesystem inspection')):
                for check in (auth._check_epoch_path, credential._check_credential_path):
                    for creating in (True, False):
                        with self.subTest(check=check.__name__, creating=creating), self.assertRaises(PermissionError):
                            check(root / 'owner.db', creating=creating)
                with self.assertRaises(PermissionError):
                    credential._initialize_disabled_owner(root, 'a' * 32, 'synthetic passphrase')
                self.assertEqual(native.call_count, 5)
