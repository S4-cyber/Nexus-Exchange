"""Synthetic path and descriptor drift checks; no authorization grant."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch
from nexus_exchange import account_vault as vault


class DescriptorPathTests(TestCase):
    def test_real_snapshot_rejects_missing_hardlinks_and_replacement(self):
        with TemporaryDirectory() as raw:
            root = Path(raw).absolute()
            file = root / 'credential.db'
            file.touch()
            first = vault._storage_descriptor_path_snapshot(str(file))
            self.assertEqual(first, vault._storage_descriptor_path_snapshot(str(file)))
            file.rename(root / 'old.db')
            file.touch()
            self.assertNotEqual(first, vault._storage_descriptor_path_snapshot(str(file)))
            with self.assertRaises(PermissionError):
                vault._storage_descriptor_path_snapshot(str(root / 'missing'))
            os.link(file, root / 'second.db')
            with self.assertRaises(PermissionError):
                vault._storage_descriptor_path_snapshot(str(file))

    @skipUnless(os.name != 'nt', 'real symlink fixture without Windows privilege')
    def test_real_redirected_ancestor_and_leaf_deny(self):
        with TemporaryDirectory() as raw:
            root = Path(raw).absolute()
            target = root / 'target'
            target.mkdir()
            (target / 'credential.db').touch()
            link = root / 'link'
            link.symlink_to(target, target_is_directory=True)
            for candidate in (link, link / 'credential.db'):
                with self.subTest(candidate=candidate.name), self.assertRaises(PermissionError):
                    vault._storage_descriptor_path_snapshot(str(candidate))

    def test_snapshot_rejects_unknown_id_and_reparse_metadata(self):
        with TemporaryDirectory() as raw:
            file = Path(raw).absolute() / 'credential.db'
            file.touch()
            actual = Path.lstat
            for overrides in ({'st_ino': 0}, {'st_file_attributes': 0x400}):
                def inspect(candidate):
                    info = actual(candidate)
                    if candidate != file:
                        return info
                    fields = dict(st_mode=info.st_mode, st_dev=info.st_dev,
                                  st_ino=info.st_ino, st_nlink=info.st_nlink,
                                  st_file_attributes=0)
                    fields.update(overrides)
                    return SimpleNamespace(**fields)
                with self.subTest(overrides=overrides), patch.object(Path, 'lstat', inspect):
                    with self.assertRaises(PermissionError):
                        vault._storage_descriptor_path_snapshot(str(file))

    def test_failed_preflight_denies_before_descriptor_query(self):
        with patch.object(vault.os, 'name', 'nt'), patch.object(
                vault, '_require_windows_fixed_drive'), patch.object(
                vault, '_storage_descriptor_path_snapshot', create=True,
                side_effect=PermissionError('unsafe')), patch.object(
                vault.ctypes, 'WinDLL', create=True) as dll:
            with self.assertRaises(PermissionError):
                vault._inspect_windows_storage_dacl('C:\\fixture')
            dll.assert_not_called()

    def test_descriptor_drift_denies_and_frees(self):
        def query(path, kind, info, owner, group, dacl, sacl, descriptor):
            owner._obj.value = 11
            dacl._obj.value = 12
            descriptor._obj.value = 13
            return 0

        def control(sd, flags, revision):
            flags._obj.value = 4
            revision._obj.value = 1
            return 1

        for after in ((2,), PermissionError('changed')):
            free = Mock(return_value=None)
            kernel = SimpleNamespace(LocalFree=free)
            api = SimpleNamespace(GetNamedSecurityInfoW=Mock(side_effect=query),
                                  GetSecurityDescriptorControl=Mock(side_effect=control))
            with self.subTest(after=after), patch.object(vault.os, 'name', 'nt'), patch.object(
                    vault, '_require_windows_fixed_drive'), patch.object(
                    vault, '_storage_descriptor_path_snapshot', create=True,
                    side_effect=[(1,), after]) as snapshot, patch.object(
                    vault.ctypes, 'WinDLL', create=True, side_effect=[kernel, api]):
                with self.assertRaises(PermissionError):
                    vault._inspect_windows_storage_dacl('C:\\fixture')
                self.assertEqual(snapshot.call_count, 2)
                free.assert_called_once()
                self.assertEqual(free.call_args.args[0].value, 13)
