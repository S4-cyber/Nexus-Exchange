"""Synthetic metadata-view regressions, with real fixture file bytes."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from nexus_exchange import system32_measurement as m


class ObservationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = Path(temp.name) / 'kernel32.dll'
        self.raw = b'owned synthetic bytes'
        self.file.write_bytes(self.raw)
        self.pin = sha256(self.raw).hexdigest()
        self.path_stamp = self.file.lstat()

    def info(self, info, **changes):
        fields = {key: getattr(info, key) for key in (
            'st_mode', 'st_dev', 'st_ino', 'st_size', 'st_mtime_ns',
            'st_ctime_ns', 'st_nlink')}
        fields['st_file_attributes'] = 0x20
        fields.update(changes)
        return SimpleNamespace(**fields)

    def measure(self):
        return m._measure(self.file, self.pin, 100, lambda: None)

    def test_windows_stable_distinct_metadata_views(self):
        path = self.info(self.path_stamp)
        handle = self.info(self.path_stamp, st_ctime_ns=path.st_ctime_ns + 100,
                           st_mtime_ns=path.st_mtime_ns + 100)
        with patch.object(m.sys, 'platform', 'win32'), \
                patch.object(Path, 'lstat', return_value=path), \
                patch.object(m.os, 'fstat', return_value=handle):
            self.assertEqual(self.measure(), self.measure())

    def test_windows_identity_size_or_link_count_disagreement_rejected(self):
        path = self.info(self.path_stamp)
        for key in ('st_ino', 'st_dev', 'st_size', 'st_nlink'):
            handle = self.info(path, **{key: getattr(path, key) + 1})
            with self.subTest(key=key), patch.object(m.sys, 'platform', 'win32'), \
                    patch.object(Path, 'lstat', return_value=path), \
                    patch.object(m.os, 'fstat', return_value=handle):
                with self.assertRaisesRegex(ValueError, 'SYSTEM32_FILE_CHANGED'):
                    self.measure()

    def test_windows_handle_and_path_changes_rejected(self):
        path = self.info(self.path_stamp)
        handle = self.info(path, st_ctime_ns=path.st_ctime_ns + 100)
        changed_handle = self.info(handle, st_ctime_ns=handle.st_ctime_ns + 1)
        changed_path = self.info(path, st_mtime_ns=path.st_mtime_ns + 1)
        for paths, handles in (([path, path], [handle, changed_handle]),
                               ([path, changed_path], [handle, handle])):
            with patch.object(m.sys, 'platform', 'win32'), \
                    patch.object(Path, 'lstat', side_effect=paths), \
                    patch.object(m.os, 'fstat', side_effect=handles):
                with self.assertRaisesRegex(ValueError, 'SYSTEM32_HASH_OR_CHANGE'):
                    self.measure()

    def test_windows_handle_view_drift_across_passes_is_rejected(self):
        path = self.info(self.path_stamp)
        first = self.info(path, st_ctime_ns=path.st_ctime_ns + 100)
        second = self.info(first, st_ctime_ns=first.st_ctime_ns + 1)
        root = self.file.parent
        root_info = self.info(root.lstat())
        obs = m.KnownDllConsistency(('kernel32.dll',), ())

        def lstat(candidate):
            return root_info if candidate == root else path

        with patch.object(m.sys, 'platform', 'win32'), \
                patch.object(Path, 'lstat', lstat), \
                patch.object(m.os, 'fstat', side_effect=[first, first, second, second]), \
                patch.object(m, '_system_directory', return_value=root), \
                patch.object(m, 'inspect_known_dll_consistency', return_value=obs):
            with self.assertRaisesRegex(ValueError, 'SYSTEM32_FILE_CHANGED'):
                m.inspect_system32((), (('kernel32.dll', 'kernel32.dll', self.pin),),
                    byte_budget=100, timeout_seconds=10, approved=True,
                    halt_check=lambda: False)

    def test_wrong_pin_rejected(self):
        self.pin = '0' * 64
        with self.assertRaisesRegex(ValueError, 'SYSTEM32_HASH_OR_CHANGE'):
            self.measure()

    def test_non_windows_cross_view_timestamp_disagreement_rejected(self):
        path = self.info(self.path_stamp)
        handle = self.info(path, st_ctime_ns=path.st_ctime_ns + 1)
        with patch.object(m.sys, 'platform', 'linux'), \
                patch.object(Path, 'lstat', return_value=path), \
                patch.object(m.os, 'fstat', return_value=handle):
            with self.assertRaisesRegex(ValueError, 'SYSTEM32_FILE_CHANGED'):
                self.measure()
