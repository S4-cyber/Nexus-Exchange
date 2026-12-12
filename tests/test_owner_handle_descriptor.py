"""Read-only handle diagnostic: no ACL enforcement or authority."""
import os
import stat
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch
from nexus_exchange import account_vault as vault


class HandleDescriptorTests(TestCase):
    def fixture(self):
        kernel, security = Mock(), Mock()
        kernel.CreateFileW.return_value = 42
        kernel.CloseHandle.return_value = 1
        kernel.LocalFree.return_value = None
        def info(handle, output):
            output._obj.attributes = 0x10
            output._obj.volume = 7
            output._obj.index_low = 9
            output._obj.links = 1
            return 1
        kernel.GetFileInformationByHandle.side_effect = info
        def query(handle, kind, flags, owner, group, dacl, sacl, descriptor):
            owner._obj.value = 11
            dacl._obj.value = 12
            descriptor._obj.value = 13
            return 0
        security.GetSecurityInfo.side_effect = query
        def control(descriptor, flags, revision):
            flags._obj.value = 0x1004
            revision._obj.value = 1
            return 1
        security.GetSecurityDescriptorControl.side_effect = control
        self.addCleanup(patch.stopall)
        patch.object(vault.os, 'name', 'nt').start()
        patch.object(vault, '_require_windows_fixed_drive').start()
        snapshot = patch.object(vault, '_storage_descriptor_path_snapshot',
                                return_value=((7, 9, stat.S_IFDIR),)).start()
        patch.object(vault.ctypes, 'WinDLL', create=True,
                     side_effect=[kernel, security]).start()
        return kernel, security, snapshot

    def test_reads_same_handle_and_releases_resources(self):
        kernel, security, snapshot = self.fixture()
        self.assertEqual(vault._inspect_windows_storage_handle_dacl('C:\\fixture'),
                         (True, True, True, True))
        self.assertEqual(kernel.CreateFileW.call_args.args,
                         ('C:\\fixture', 0x20080, 3, None, 3, 0x02200000, None))
        self.assertEqual(security.GetSecurityInfo.call_args.args[:3], (42, 1, 5))
        self.assertEqual(kernel.GetFileInformationByHandle.call_count, 2)
        self.assertEqual(snapshot.call_count, 2)
        kernel.LocalFree.assert_called_once()
        kernel.CloseHandle.assert_called_once_with(42)

    def test_mismatched_opened_identity_denies_before_query(self):
        kernel, security, snapshot = self.fixture()
        snapshot.return_value = ((7, 10, stat.S_IFDIR),)
        with self.assertRaises(PermissionError):
            vault._inspect_windows_storage_handle_dacl('C:\\fixture')
        security.GetSecurityInfo.assert_not_called()
        kernel.CloseHandle.assert_called_once_with(42)

    def test_failed_query_releases_partial_descriptor_and_handle(self):
        kernel, security, _ = self.fixture()
        def failure(*args):
            args[-1]._obj.value = 13
            return 5
        security.GetSecurityInfo.side_effect = failure
        with self.assertRaises(PermissionError):
            vault._inspect_windows_storage_handle_dacl('C:\\fixture')
        kernel.LocalFree.assert_called_once()
        kernel.CloseHandle.assert_called_once_with(42)

    def test_path_drift_denies_after_query(self):
        kernel, security, snapshot = self.fixture()
        snapshot.side_effect = [((7, 9, stat.S_IFDIR),), ((7, 10, stat.S_IFDIR),)]
        with self.assertRaises(PermissionError):
            vault._inspect_windows_storage_handle_dacl('C:\\fixture')
        kernel.LocalFree.assert_called_once()
        kernel.CloseHandle.assert_called_once_with(42)

    def test_invalid_handle_never_queried_or_closed(self):
        kernel, security, _ = self.fixture()
        kernel.CreateFileW.return_value = vault.ctypes.c_void_p(-1).value
        with self.assertRaises(PermissionError):
            vault._inspect_windows_storage_handle_dacl('C:\\fixture')
        security.GetSecurityInfo.assert_not_called()
        kernel.CloseHandle.assert_not_called()

    @skipUnless(os.name == 'nt', 'native Windows handle diagnostic')
    def test_native_directory_and_file(self):
        with TemporaryDirectory() as raw:
            folder = Path(raw).absolute()
            file = folder / 'fixture.db'
            file.touch()
            for path in (folder, file):
                with self.subTest(path=path.name):
                    metadata = vault._inspect_windows_storage_handle_dacl(str(path))
                    self.assertEqual(len(metadata), 4)
                    self.assertTrue(metadata[0])
