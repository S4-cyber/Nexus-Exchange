"""Read-only descriptor metadata; never interpret it as effective access."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from nexus_exchange import account_vault as vault


class OwnerWindowsDaclMetadataTests(TestCase):
    def observe(self, *, status=0, owner=11, dacl=12, descriptor=13,
                flags=4, revision=1, ok=1, free_result=None):
        def query(path, kind, info, owner_out, group, acl_out, sacl, sd_out):
            self.assertEqual((path, kind, info, group, sacl), ('C:\\fixture', 1, 5, None, None))
            owner_out._obj.value = owner
            acl_out._obj.value = dacl
            sd_out._obj.value = descriptor
            return status

        def control(sd, flags_out, revision_out):
            self.assertEqual(sd.value, descriptor)
            flags_out._obj.value = flags
            revision_out._obj.value = revision
            return ok

        free = Mock(return_value=free_result)
        api = SimpleNamespace(GetNamedSecurityInfoW=Mock(side_effect=query),
                              GetSecurityDescriptorControl=Mock(side_effect=control))
        kernel = SimpleNamespace(LocalFree=free)
        with patch.object(vault.os, 'name', 'nt'), patch.object(
                vault, '_require_windows_fixed_drive', create=True) as drive, patch.object(
                vault, '_storage_descriptor_path_snapshot', return_value=(1,)), patch.object(
                vault.ctypes, 'WinDLL', create=True, side_effect=[kernel, api]) as dll:
            try:
                return vault._inspect_windows_storage_dacl('C:\\fixture')
            finally:
                drive.assert_called_once_with('C:\\')
                self.assertEqual([c.args for c in dll.call_args_list],
                                 [('kernel32.dll',), ('advapi32.dll',)])
                self.assertTrue(all(c.kwargs == {'winmode': 0x800} for c in dll.call_args_list))
                if descriptor:
                    free.assert_called_once()
                    self.assertEqual(free.call_args.args[0].value, descriptor)
                else:
                    free.assert_not_called()

    def test_metadata_distinguishes_absent_null_and_protected(self):
        for flags, dacl, expected in ((0, None, (True, False, False, False)),
                (4, None, (True, True, False, False)), (4, 12, (True, True, True, False)),
                (0x1004, 12, (True, True, True, True))):
            with self.subTest(flags=flags, dacl=dacl):
                self.assertEqual(self.observe(flags=flags, dacl=dacl), expected)
        self.assertEqual(self.observe(owner=None), (False, True, True, False))

    def test_native_errors_and_inconsistent_metadata_deny(self):
        for options in ({'status': 5}, {'descriptor': None}, {'ok': 0},
                        {'revision': 2}, {'flags': 0}, {'free_result': 13}):
            with self.subTest(options=options), self.assertRaises(PermissionError):
                self.observe(**options)

    def test_invalid_namespace_denied_before_native_calls(self):
        with patch.object(vault.os, 'name', 'nt'), patch.object(
                vault.ctypes, 'WinDLL', create=True) as dll:
            for path in (None, 'relative', 'C:\\..\\fixture', 'C:\\fixture:stream',
                         '\\\\server\\share\\fixture', 'C:\\bad\x00name'):
                with self.subTest(path=path), self.assertRaises(PermissionError):
                    vault._inspect_windows_storage_dacl(path)
            dll.assert_not_called()

    @skipUnless(os.name == 'nt', 'native Windows descriptor metadata')
    def test_native_temporary_directory_descriptor(self):
        with TemporaryDirectory() as raw:
            metadata = vault._inspect_windows_storage_dacl(str(Path(raw).absolute()))
            self.assertEqual(metadata[:3], (True, True, True))
            self.assertIs(type(metadata[3]), bool)
