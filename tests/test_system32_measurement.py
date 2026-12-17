import hashlib
import os
from pathlib import Path, PureWindowsPath
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from nexus_exchange import system32_measurement as m
from nexus_exchange import known_dll_consistency as graph
from nexus_exchange import windows_known_dlls as registry


class System32MeasurementTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'System32'
        self.root.mkdir()
        self.file = self.root / 'kernel32.dll'
        self.file.write_bytes(b'synthetic library')
        self.pin = hashlib.sha256(self.file.read_bytes()).hexdigest()
        self.graph = (('llama-cli.exe', ('kernel32.dll', 'unknown.dll')),)
        self.bindings = (('kernel32.dll', 'kernel32.dll', self.pin),
                         ('unknown.dll', 'unknown.dll', 'a' * 64))
        self.obs = m.KnownDllConsistency(('kernel32.dll',), ('unknown.dll',))
        directory_patch = patch.object(m, '_system_directory', return_value=self.root)
        self.directory = directory_patch.start()
        self.addCleanup(directory_patch.stop)
        classify_patch = patch.object(m, 'inspect_known_dll_consistency', return_value=self.obs)
        self.classify = classify_patch.start()
        self.addCleanup(classify_patch.stop)

    def inspect(self, **kwargs):
        opts = dict(byte_budget=128, timeout_seconds=10, approved=True, halt_check=lambda: False)
        opts.update(kwargs)
        return m.inspect_system32(self.graph, self.bindings, **opts)

    def require_identity(self):
        # Some Windows/Python/filesystem combinations omit descriptor file IDs.
        # This diagnostic intentionally cannot operate in that case.
        fd = os.open(self.file, os.O_RDONLY)
        try:
            if not os.fstat(fd).st_ino or not self.file.lstat().st_ino or not self.root.lstat().st_ino:
                self.skipTest('file identity unavailable on fixture filesystem')
        finally:
            os.close(fd)

    def test_measure_only_direct_known(self):
        self.require_identity()
        result = self.inspect()
        self.assertEqual(result.files, (('kernel32.dll', self.pin),))
        self.assertEqual(result.unresolved, ('unknown.dll',))
        self.assertEqual(result.total_bytes, len(b'synthetic library'))
        self.assertFalse(result.loader_verified)
        self.assertFalse(result.execution_authority)
        self.assertFalse(result.os_attested)

    def test_hardlink_only_in_known_scope(self):
        self.require_identity()
        os.link(self.file, self.root / 'alias.dll')
        result = self.inspect()
        self.assertEqual(result.multilink_names, ('kernel32.dll',))
        self.assertFalse(result.execution_authority)

    def test_modified_or_missing_bytes_rejected(self):
        self.require_identity()
        self.file.write_bytes(b'modified')
        with self.assertRaises(ValueError):
            self.inspect()
        self.file.unlink()
        with self.assertRaises(ValueError):
            self.inspect()

    def test_root_and_classification_drift(self):
        self.require_identity()
        self.directory.side_effect = [self.root, self.root.parent]
        with self.assertRaises(ValueError):
            self.inspect()
        self.directory.side_effect = None
        self.classify.side_effect = [self.obs, m.KnownDllConsistency((), ('kernel32.dll', 'unknown.dll'))]
        with self.assertRaises(ValueError):
            self.inspect()

    def test_empty_known_scope_does_not_read_directory(self):
        self.classify.return_value = m.KnownDllConsistency((), ('kernel32.dll', 'unknown.dll'))
        with self.assertRaises(ValueError):
            self.inspect()
        self.directory.assert_not_called()

    def test_budget_and_halt(self):
        with self.assertRaises(PermissionError):
            self.inspect(approved=1)
        self.directory.assert_not_called()
        with self.assertRaises(PermissionError):
            self.inspect(halt_check=lambda: True)
        self.directory.assert_not_called()
        self.require_identity()
        with self.assertRaises(ValueError):
            self.inspect(byte_budget=1)

    def test_path_validation(self):
        self.assertEqual(m._parse_system_root(r'C:\Windows'), PureWindowsPath(r'C:\Windows\System32'))
        for value in (r'\\server\share', r'C:\Windows\..', r'C:Windows', 'C:\\',
                      r'C:\Windows\CON', r'C:\Windows\x:y', r'C:\Windows\x.',
                      r'C:/Windows', None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                m._parse_system_root(value)

    def test_symlink_rejected(self):
        self.file.unlink()
        target = self.root / 'target.dll'
        target.write_bytes(b'synthetic library')
        try:
            self.file.symlink_to(target)
        except OSError:
            self.skipTest('symlink creation unavailable')
        with self.assertRaises(ValueError):
            self.inspect()

    def test_missing_identity_rejected(self):
        with patch.object(m.os, 'fstat', return_value=os.stat_result((0o100644, 0, 0, 1, 0, 0, 17, 0, 0, 0))):
            with self.assertRaises(ValueError):
                self.inspect()

    def test_real_graph_and_registry_contract(self):
        self.require_identity()
        with patch.object(m, 'inspect_known_dll_consistency', graph.inspect_known_dll_consistency), patch.object(registry, '_read_names', return_value=('kernel32.dll',)) as read:
            result = self.inspect()
            self.assertEqual(result.unresolved, ('unknown.dll',))
            self.assertEqual(read.call_count, 4)
            with self.assertRaises(ValueError):
                m.inspect_system32(self.graph, self.bindings[:1], byte_budget=128,
                    timeout_seconds=10, approved=True, halt_check=lambda: False)
            self.assertEqual(read.call_count, 4)

    def test_deadline_before_registry(self):
        with patch.object(m, 'monotonic', side_effect=[0, 11]):
            with self.assertRaises(TimeoutError):
                self.inspect()
        self.classify.assert_not_called()
        self.directory.assert_not_called()


class FileAttributeTests(unittest.TestCase):
    def test_unavailable_and_invalid_windows_attributes_rejected(self):
        for value in (None, -1, False, '0', 0x400):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'SYSTEM32_UNSAFE_OR_UNAVAILABLE_IDENTITY'):
                m._identity(SimpleNamespace(st_mode=0o100644, st_ino=2,
                    st_dev=1, st_nlink=1, st_file_attributes=value))

    def test_missing_windows_attributes_rejected(self):
        info = SimpleNamespace(st_mode=0o100644, st_ino=2, st_dev=1, st_nlink=1)
        with patch.object(m.sys, 'platform', 'win32'):
            with self.assertRaisesRegex(ValueError, 'SYSTEM32_UNSAFE_OR_UNAVAILABLE_IDENTITY'):
                m._identity(info)
        with patch.object(m.sys, 'platform', 'linux'):
            self.assertEqual(m._identity(info), (1, 2))

    def test_valid_windows_attributes_preserve_identity(self):
        info = SimpleNamespace(st_mode=0o100644, st_ino=2, st_dev=1,
                               st_nlink=2, st_file_attributes=0x20)
        with patch.object(m.sys, 'platform', 'win32'):
            self.assertEqual(m._identity(info), (1, 2))


class NativeRootTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == 'win32' and sys.maxsize > 2**32, '64-bit Windows required')
    def test_native_registry_root(self):
        root = m._system_directory()
        self.assertEqual(root.name.lower(), 'system32')
        self.assertTrue(root.is_dir())
