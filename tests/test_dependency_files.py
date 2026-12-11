import hashlib
from pathlib import Path
import tempfile
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from nexus_exchange.dependency_files import inspect_dependency_files
from nexus_exchange import dependency_files as module


def digest(data):
    return hashlib.sha256(data).hexdigest()


class DependencyFilesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.data = b'fixture DLL bytes'
        self.path = self.root / 'test.dll'
        self.path.write_bytes(self.data)
        self.pins = {'test.dll': digest(self.data)}

    def inspect(self, **overrides):
        args = dict(approved=True, halt_check=lambda: False, byte_budget=1024,
                    timeout_seconds=30)
        args.update(overrides)
        return inspect_dependency_files(self.root, self.pins, **args)

    def test_matching_bytes_do_not_authorize_execution(self):
        result = self.inspect()
        self.assertEqual(result.file_count, 1)
        self.assertEqual(result.total_bytes, len(self.data))
        self.assertEqual(result.files, (('test.dll', digest(self.data)),))
        self.assertFalse(result.loader_verified)
        self.assertFalse(result.os_build_verified)
        self.assertFalse(result.execution_authority)
        self.assertFalse(result.external_authority)

    def test_wrong_hash_and_missing_file(self):
        self.path.write_bytes(b'wrong')
        with self.assertRaises(ValueError):
            self.inspect()
        self.path.unlink()
        with self.assertRaises(OSError):
            self.inspect()

    def test_reject_path_and_device_names_before_reading(self):
        for name in ('../test.dll', 'C:bad.dll', 'con.dll', 'Test.dll', 'test.dll:stream', 'x.exe'):
            self.pins = {name: digest(self.data)}
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.inspect()

    def test_budget_is_aggregate(self):
        (self.root / 'other.dll').write_bytes(self.data)
        self.pins['other.dll'] = digest(self.data)
        with self.assertRaises(ValueError):
            self.inspect(byte_budget=len(self.data))

    def test_hardlink_rejected(self):
        import os
        try:
            os.link(self.path, self.root / 'link.dll')
        except OSError:
            self.skipTest('hardlinks unavailable')
        with self.assertRaises(ValueError):
            self.inspect()

    def test_symlink_rejected(self):
        link = self.root / 'link.dll'
        try:
            link.symlink_to(self.path)
        except OSError:
            self.skipTest('symlinks unavailable')
        self.pins = {'link.dll': digest(self.data)}
        with self.assertRaises(ValueError):
            self.inspect()

    def test_no_consent_or_halt_no_io(self):
        with patch('nexus_exchange.dependency_files.os.open') as opened:
            for args in ({'approved': False}, {'halt_check': lambda: True}, {'halt_check': lambda: None}):
                with self.assertRaises(PermissionError):
                    self.inspect(**args)
            opened.assert_not_called()

    def test_same_size_mutation_between_passes(self):
        from nexus_exchange import dependency_files as module
        original = module._read
        calls = []
        def changed(*args, **kwargs):
            result = original(*args, **kwargs)
            calls.append(1)
            if len(calls) == 1:
                self.path.write_bytes(b'x' * len(self.data))
            return result
        with patch.object(module, '_read', side_effect=changed):
            with self.assertRaises(ValueError):
                self.inspect()
        self.assertEqual(len(calls), 1)

    def test_empty_explicit_set_and_invalid_pins(self):
        self.pins = {}
        self.assertEqual(self.inspect().file_count, 0)
        self.pins = {'test.dll': 'latest'}
        with self.assertRaises(ValueError):
            self.inspect()

    def test_deadline(self):
        with patch('nexus_exchange.dependency_files.monotonic', side_effect=[0, 31]):
            with self.assertRaises(TimeoutError):
                self.inspect()


class FileAttributeTests(unittest.TestCase):
    def test_unavailable_and_invalid_attributes_rejected(self):
        for value in (None, -1, False, '0', 0x400):
            info = SimpleNamespace(st_mode=0o100644, st_nlink=1,
                                   st_file_attributes=value)
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'DEPENDENCY_FILE_UNSAFE_PATH'):
                module._plain(info)

    def test_missing_windows_attributes_rejected_for_file_and_directory(self):
        for directory, mode in ((False, 0o100644), (True, 0o40755)):
            info = SimpleNamespace(st_mode=mode, st_nlink=1)
            with self.subTest(directory=directory), patch.object(sys, 'platform', 'win32'):
                with self.assertRaisesRegex(ValueError, 'DEPENDENCY_FILE_UNSAFE_PATH'):
                    module._plain(info, directory=directory)
            with patch.object(sys, 'platform', 'linux'):
                self.assertIs(module._plain(info, directory=directory), info)

    def test_valid_attributes_do_not_relax_hardlink_rejection(self):
        info = SimpleNamespace(st_mode=0o100644, st_nlink=1,
                               st_file_attributes=0x20)
        self.assertIs(module._plain(info), info)
        info.st_nlink = 2
        with self.assertRaisesRegex(ValueError, 'DEPENDENCY_FILE_UNSAFE_PATH'):
            module._plain(info)


if __name__ == '__main__':
    unittest.main()
