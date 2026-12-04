import unittest
from unittest.mock import MagicMock, patch
import sys

from nexus_exchange import windows_known_dlls as w


class KnownDllTests(unittest.TestCase):
    def inspect(self, names=('kernel32.dll', 'unknown.dll'), **kwargs):
        options = dict(approved=True, halt_check=lambda: False)
        options.update(kwargs)
        return w.inspect_known_dlls(names, **options)

    def test_classifies_without_granting_authority(self):
        with patch.object(w, '_read_names', return_value=('kernel32.dll', 'ntdll.dll')):
            result = self.inspect()
        self.assertEqual(result.declared_known, ('kernel32.dll',))
        self.assertEqual(result.not_observed, ('unknown.dll',))
        self.assertFalse(result.loader_verified)
        self.assertFalse(result.execution_authority)

    def test_changes_rejected(self):
        with patch.object(w, '_read_names', side_effect=[('kernel32.dll',), ('ntdll.dll',)]):
            with self.assertRaises(ValueError):
                self.inspect()

    def test_invalid_names_before_registry(self):
        with patch.object(w, '_read_names') as read:
            for names in (('a.dll', 'a.dll'), ('../a.dll',), ('A.dll',), ('con.dll',), ['a.dll'], ('z.dll','a.dll')):
                with self.subTest(names=names), self.assertRaises(ValueError):
                    self.inspect(names)
            read.assert_not_called()

    def test_consent_and_halt(self):
        with patch.object(w, '_read_names') as read:
            for kwargs in (dict(approved=1), dict(halt_check=lambda: None), dict(halt_check=lambda: True)):
                with self.assertRaises(PermissionError):
                    self.inspect(**kwargs)
            read.assert_not_called()
        with patch.object(w, '_read_names', return_value=('kernel32.dll',)):
            with self.assertRaises(PermissionError):
                self.inspect(halt_check=iter([False, True]).__next__)

    def test_unavailable_redacted(self):
        with patch.object(w, '_read_names', side_effect=OSError('private path')):
            with self.assertRaises(ValueError) as error:
                self.inspect()
        self.assertNotIn('private path', str(error.exception))

    def test_registry_shape(self):
        self.assertEqual(w._normalize_rows((('Kernel32','KERNEL32.DLL',1), ('DllDirectory','C:\\Windows\\System32',2)), 1), ('kernel32.dll',))
        for rows in ((('x','../x.dll',1),), (('x','x.dll',2),), (('x','x.dll',1),('y','X.DLL',1)), (('x','con.dll',1),), (('x','K.dll',1),)):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                w._normalize_rows(rows, 1)

    def test_native_reader_contract(self):
        registry = MagicMock()
        registry.KEY_READ = 1
        registry.KEY_WOW64_64KEY = 256
        registry.REG_SZ = 1
        registry.QueryInfoKey.return_value = (0, 2, 123)
        registry.EnumValue.side_effect = [('Kernel32', 'kernel32.dll', 1),
                                          ('NtDll', 'ntdll.dll', 1)] * 2
        with patch.dict(sys.modules, {'winreg': registry}), patch.object(w.sys, 'platform', 'win32'):
            result = self.inspect()
        self.assertEqual(result.declared_known, ('kernel32.dll',))
        registry.OpenKey.assert_called_with(registry.HKEY_LOCAL_MACHINE, w._KEY, 0, 257)
        self.assertEqual(registry.OpenKey.call_count, 2)
        self.assertEqual(registry.EnumValue.call_count, 4)
        registry.SetValueEx.assert_not_called()

    def test_registry_drift_during_enumeration(self):
        registry = MagicMock()
        registry.KEY_READ = 1
        registry.KEY_WOW64_64KEY = 256
        registry.REG_SZ = 1
        registry.QueryInfoKey.side_effect = [(0, 1, 123), (0, 1, 124)]
        registry.EnumValue.return_value = ('Kernel32', 'kernel32.dll', 1)
        with patch.dict(sys.modules, {'winreg': registry}), patch.object(w.sys, 'platform', 'win32'):
            with self.assertRaises(ValueError):
                self.inspect()
        self.assertEqual(registry.OpenKey.call_count, 1)

    @unittest.skipUnless(sys.platform == 'win32', 'native Windows registry required')
    def test_native_read(self):
        names = w._read_names(lambda: None)
        self.assertTrue(names)
        result = self.inspect(names)
        self.assertEqual(result.declared_known, names)
        self.assertEqual(result.not_observed, ())
        self.assertFalse(result.loader_verified)
