import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from nexus_exchange import windows_build as wb


class WindowsBuildTests(unittest.TestCase):
    def inspect(self, expected='10.0.26100.1234', **kwargs):
        options = dict(approved=True, halt_check=lambda: False)
        options.update(kwargs)
        return wb.inspect_windows_build(expected, **options)

    def test_matching_observations_are_not_authority(self):
        with patch.object(wb, '_observe', return_value='10.0.26100.1234') as read:
            receipt = self.inspect()
        self.assertEqual(read.call_count, 2)
        self.assertEqual(receipt.windows_build, '10.0.26100.1234')
        self.assertFalse(receipt.os_attested or receipt.loader_verified or receipt.execution_authority or receipt.external_authority)

    def test_wrong_or_changed_build(self):
        for values in [('10.0.26100.1',)*2, ('10.0.26100.1234', '10.0.26100.2')]:
            with self.subTest(values=values), patch.object(wb, '_observe', side_effect=values):
                with self.assertRaisesRegex(ValueError, 'WINDOWS_BUILD_MISMATCH'):
                    self.inspect()

    def test_denied_before_read(self):
        with patch.object(wb, '_observe') as read:
            for kwargs in (dict(approved=1), dict(halt_check=lambda: True), dict(halt_check=None)):
                with self.assertRaises(PermissionError):
                    self.inspect(**kwargs)
            for expected in ('10.0.026100.1234', '10.0.26100.0001', '10.0.26100.1234\n', None):
                with self.assertRaises(ValueError):
                    self.inspect(expected)
            read.assert_not_called()

    def test_halt_between_reads(self):
        with patch.object(wb, '_observe', return_value='10.0.26100.1234') as read:
            with self.assertRaises(PermissionError):
                self.inspect(halt_check=MagicMock(side_effect=[False, True]))
            read.assert_called_once()

    def test_non_windows_denied(self):
        with patch.object(sys, 'platform', 'linux'):
            with self.assertRaisesRegex(ValueError, 'WINDOWS_BUILD_UNSUPPORTED'):
                self.inspect()

    def test_registry_types_and_version_crosscheck(self):
        reg = MagicMock()
        reg.REG_SZ, reg.REG_DWORD = 1, 4
        reg.KEY_QUERY_VALUE, reg.KEY_WOW64_64KEY = 1, 256
        with patch.dict(sys.modules, {'winreg': reg}), patch.object(sys, 'platform', 'win32'), patch.object(sys, 'getwindowsversion', return_value=SimpleNamespace(platform_version=(10, 0, 26100)), create=True):
            reg.QueryValueEx.side_effect = [('26100', 1), (1234, 4)]
            self.assertEqual(wb._observe(), '10.0.26100.1234')
            reg.OpenKey.assert_called_once_with(reg.HKEY_LOCAL_MACHINE, wb._KEY, 0, 257)
            for rows in ([('26100', 4), (1234, 4)], [('26100', 1), (True, 4)], [('26000', 1), (1234, 4)], [('26100', 1), (1000000, 4)]):
                reg.QueryValueEx.side_effect = rows
                with self.assertRaisesRegex(ValueError, 'WINDOWS_BUILD_INVALID'):
                    wb._observe()
            reg.QueryValueEx.side_effect = OSError('private detail')
            with self.assertRaisesRegex(ValueError, '^WINDOWS_BUILD_UNAVAILABLE$'):
                wb._observe()

    @unittest.skipUnless(sys.platform == 'win32', 'native Windows registry required')
    def test_native_registry_observation(self):
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, wb._KEY, 0, winreg.KEY_QUERY_VALUE | winreg.KEY_WOW64_64KEY) as key:
            build = winreg.QueryValueEx(key, 'CurrentBuildNumber')[0]
            ubr = winreg.QueryValueEx(key, 'UBR')[0]
        expected = f'10.0.{build}.{ubr}'
        if sys.getwindowsversion().platform_version != (10, 0, int(build)):
            with self.assertRaisesRegex(ValueError, 'WINDOWS_BUILD_INVALID'):
                self.inspect(expected)
        else:
            self.assertEqual(self.inspect(expected).windows_build, expected)


if __name__ == '__main__':
    unittest.main()
