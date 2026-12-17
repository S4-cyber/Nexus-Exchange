"""Read-only volume capability checks; no ACL changes or external storage."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from nexus_exchange import account_vault as vault


class OwnerWindowsAclVolumeTests(TestCase):
    def test_required_flags_and_native_signature(self):
        for flags, admitted in ((0, False), (8, True), (0x88, True),
                                (0x80008, False), (0x80000, False)):
            def respond(root, label, label_size, serial, maximum, output, fs, fs_size):
                output._obj.value = flags
                return 1

            query = Mock(side_effect=respond)
            with self.subTest(flags=flags), patch.object(vault.os, 'name', 'nt'), patch.object(
                    vault.ctypes, 'WinDLL', create=True,
                    return_value=SimpleNamespace(GetVolumeInformationW=query)) as dll:
                if admitted:
                    self.assertIsNone(vault._require_windows_acl_volume('C:\\'))
                else:
                    with self.assertRaises(PermissionError):
                        vault._require_windows_acl_volume('C:\\')
                dll.assert_called_once_with('kernel32.dll', winmode=0x800)
                self.assertEqual(query.call_args.args[:5], ('C:\\', None, 0, None, None))
                self.assertEqual(query.call_args.args[6:], (None, 0))
                self.assertEqual(query.argtypes, [vault.wintypes.LPCWSTR, vault.wintypes.LPWSTR,
                    vault.wintypes.DWORD, vault.wintypes.LPDWORD, vault.wintypes.LPDWORD,
                    vault.wintypes.LPDWORD, vault.wintypes.LPWSTR, vault.wintypes.DWORD])
                self.assertIs(query.restype, vault.wintypes.BOOL)

    def test_failed_query_never_admits_even_with_flags(self):
        for result in (0, None, True):
            def respond(*args):
                args[5]._obj.value = 8
                return result

            with self.subTest(result=result), patch.object(vault.os, 'name', 'nt'), patch.object(
                    vault.ctypes, 'WinDLL', create=True,
                    return_value=SimpleNamespace(GetVolumeInformationW=Mock(side_effect=respond))):
                with self.assertRaises(PermissionError):
                    vault._require_windows_acl_volume('C:\\')
        with patch.object(vault.os, 'name', 'nt'), patch.object(
                vault.ctypes, 'WinDLL', create=True, side_effect=OSError('fixture')):
            with self.assertRaises(PermissionError):
                vault._require_windows_acl_volume('C:\\')

    def test_invalid_root_and_platform_never_query(self):
        with patch.object(vault.ctypes, 'WinDLL', create=True) as dll:
            with patch.object(vault.os, 'name', 'nt'):
                for root in (None, '', 'C:', 'C:\\folder', 'C:/', 3):
                    with self.subTest(root=root), self.assertRaises(PermissionError):
                        vault._require_windows_acl_volume(root)
            with patch.object(vault.os, 'name', 'posix'), self.assertRaises(PermissionError):
                vault._require_windows_acl_volume('C:\\')
            dll.assert_not_called()

    def test_fixed_drive_requires_acl_capability(self):
        drive = Mock(return_value=3)
        volume = Mock(return_value=0)
        with patch.object(vault.os, 'name', 'nt'), patch.object(
                vault.ctypes, 'WinDLL', create=True, return_value=SimpleNamespace(
                    GetDriveTypeW=drive, GetVolumeInformationW=volume)):
            with self.assertRaises(PermissionError):
                vault._require_windows_fixed_drive('C:\\')
            volume.assert_called_once()
            volume.reset_mock()
            drive.return_value = 4
            with self.assertRaises(PermissionError):
                vault._require_windows_fixed_drive('C:\\')
            volume.assert_not_called()

    @skipUnless(os.name == 'nt', 'native Windows volume capability')
    def test_native_temporary_volume_supports_acl(self):
        with TemporaryDirectory() as raw:
            self.assertIsNone(vault._require_windows_acl_volume(Path(raw).absolute().anchor))
