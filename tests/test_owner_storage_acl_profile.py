"""Synthetic ACL profile tests; no real credential or permission changes."""
import os
import struct
import unittest
import ctypes
from unittest.mock import Mock, patch
from nexus_exchange import account_vault as vault

from nexus_exchange.account_vault import _matches_owner_acl_profile, _owner_acl_parse_allow_ace, _OWNER_ACL_FULL, _OWNER_ACL_SYSTEM, _OWNER_ACL_ADMINS


def sid(*parts, authority=5):
    return bytes((1, len(parts))) + authority.to_bytes(6, 'big') + struct.pack('<' + 'I'*len(parts), *parts)


OWNER = sid(21, 111, 222, 333, 1001)
OTHER = sid(21, 111, 222, 333, 1002)
EVERYONE = sid(0, authority=1)


def ace(who=OWNER, *, mask=_OWNER_ACL_FULL, flags=0, kind=0):
    return struct.pack('<BBHI', kind, flags, 8 + len(who), mask) + who


class OwnerStorageAclProfileTests(unittest.TestCase):
    def check(self, entries, **overrides):
        args = dict(owner_sid=OWNER, process_sid=OWNER, protected=True, directory=False)
        args.update(overrides)
        return _matches_owner_acl_profile(entries=entries, **args)

    def test_explicit_private_profile_matches(self):
        self.assertTrue(self.check((ace(),)))
        self.assertTrue(self.check((ace(_OWNER_ACL_SYSTEM), ace(), ace(_OWNER_ACL_ADMINS))))
        self.assertTrue(self.check(tuple(ace(who, flags=3) for who in (OWNER, _OWNER_ACL_SYSTEM, _OWNER_ACL_ADMINS)), directory=True))

    def test_separate_inherited_file_profile_is_narrow(self):
        args = dict(protected=False, inherited_file=True)
        self.assertTrue(self.check((ace(flags=16),), **args))
        self.assertTrue(self.check(tuple(ace(who, flags=16) for who in
                                        (OWNER, _OWNER_ACL_SYSTEM, _OWNER_ACL_ADMINS)), **args))
        for entries in ((ace(),), (ace(flags=17),), (ace(flags=16, mask=1),),
                        (ace(flags=16, kind=1),), (ace(flags=16), ace(OTHER, flags=16)),
                        (ace(flags=16), ace(EVERYONE, flags=16)),
                        (ace(flags=16), ace(flags=16)), (ace(_OWNER_ACL_SYSTEM, flags=16),)):
            self.assertFalse(self.check(entries, **args))
        for overrides in (dict(protected=True), dict(directory=True), dict(inherited_file=1),
                          dict(process_sid=OTHER), dict(inherited_file=False)):
            self.assertFalse(self.check((ace(flags=16),), **(args | overrides)))
        self.assertFalse(self.check((ace(flags=16),)))
        self.assertTrue(self.check((ace(),)))

    def test_unknown_trustee_and_wrong_owner_deny(self):
        for who in (OTHER, EVERYONE):
            with self.subTest(who=who):
                self.assertFalse(self.check((ace(), ace(who))))
        self.assertFalse(self.check((ace(),), process_sid=OTHER))
        self.assertFalse(self.check((ace(_OWNER_ACL_SYSTEM),), owner_sid=_OWNER_ACL_SYSTEM, process_sid=_OWNER_ACL_SYSTEM))

    def test_no_owner_grant_null_empty_or_unprotected_denies(self):
        for entries in (None, (), (ace(_OWNER_ACL_SYSTEM),), (ace(), ace()), (ace(), ace(_OWNER_ACL_SYSTEM), ace(_OWNER_ACL_ADMINS), ace())):
            with self.subTest(entries=entries):
                self.assertFalse(self.check(entries))
        self.assertFalse(self.check((ace(),), protected=False))
        self.assertFalse(self.check((ace(),), protected=1))

    def test_reject_partial_generic_inherited_deny_and_callback_entries(self):
        for entry in (ace(mask=1), ace(mask=0x10000000), ace(flags=0x10), ace(flags=3), ace(kind=1), ace(kind=9)):
            with self.subTest(entry=entry):
                self.assertFalse(self.check((entry,)))
        self.assertFalse(self.check((ace(),), directory=True))
        self.assertFalse(self.check((ace(flags=7),), directory=True))

    def test_malformed_entry_and_sid_rejected_without_exception(self):
        raw = ace()
        for entry in (None, bytearray(raw), raw[:-1], raw+b'\0'*4,
                      ace(b'\x01\x0f'+b'\0'*6), ace(b'\x02\x01'+b'\0'*10), ace(b'\x01\x00'+b'\0'*6)):
            with self.subTest(entry=entry):
                self.assertIsNone(_owner_acl_parse_allow_ace(entry))
                self.assertFalse(self.check((entry,)))
        self.assertFalse(self.check((raw,), owner_sid=b'bad'))
        self.assertFalse(self.check((raw,), directory=1))

    @unittest.skipUnless(os.name == 'nt', 'native Windows ACL profile diagnostic')
    def test_native_handle_diagnostic_is_read_only(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from nexus_exchange.account_vault import _inspect_windows_storage_handle_dacl
        with TemporaryDirectory() as folder:
            file = Path(folder) / 'owned-fixture.bin'
            file.write_bytes(b'fixture')
            for path in (Path(folder), file):
                with self.subTest(path=path.name):
                    result = _inspect_windows_storage_handle_dacl(str(path.absolute()), _strict_profile=True)
                    self.assertIs(type(result), bool)
            self.assertEqual(file.read_bytes(), b'fixture')

    @unittest.skipUnless(os.name == 'nt', 'native Windows ACL API fixture')
    def test_native_positive_and_broad_grant_in_memory(self):
        import csv
        import ctypes
        from ctypes import wintypes
        from pathlib import Path
        import re
        import subprocess
        from nexus_exchange.account_vault import _native_profile

        # Independent current-token observation; capture locally, never print SID.
        whoami = Path(os.environ['SystemRoot']) / 'System32' / 'whoami.exe'
        result = subprocess.run([str(whoami), '/user', '/fo', 'csv', '/nh'],
                                capture_output=True, check=True, timeout=15,
                                encoding='utf-8', errors='replace')
        user = next(csv.reader(result.stdout.splitlines()))[-1].strip()
        self.assertTrue(re.fullmatch(r'S-1-\d+(?:-\d+){1,15}', user) is not None)
        if user in ('S-1-5-18', 'S-1-5-32-544'):
            self.skipTest('ordinary owner token unavailable')
        kernel = ctypes.WinDLL('kernel32.dll', winmode=0x800)
        security = ctypes.WinDLL('advapi32.dll', winmode=0x800)
        ptr, dword, bool_t = ctypes.c_void_p, wintypes.DWORD, wintypes.BOOL
        convert = security.ConvertStringSecurityDescriptorToSecurityDescriptorW
        convert.argtypes = [wintypes.LPCWSTR, dword, ctypes.POINTER(ptr), ctypes.POINTER(dword)]
        convert.restype = bool_t
        owner_api = security.GetSecurityDescriptorOwner
        owner_api.argtypes = [ptr, ctypes.POINTER(ptr), ctypes.POINTER(bool_t)]
        owner_api.restype = bool_t
        dacl_api = security.GetSecurityDescriptorDacl
        dacl_api.argtypes = [ptr, ctypes.POINTER(bool_t), ctypes.POINTER(ptr), ctypes.POINTER(bool_t)]
        dacl_api.restype = bool_t
        free = kernel.LocalFree
        free.argtypes, free.restype = [ptr], ptr
        for extra, expected in (('', True), ('(A;OICI;FA;;;WD)', False)):
            descriptor, owner, dacl = ptr(), ptr(), ptr()
            defaulted, present = bool_t(), bool_t()
            self.assertTrue(convert(f'O:{user}D:P(A;OICI;FA;;;{user}){extra}', 1,
                                    ctypes.byref(descriptor), None))
            try:
                self.assertTrue(owner_api(descriptor, ctypes.byref(owner), ctypes.byref(defaulted)))
                self.assertTrue(dacl_api(descriptor, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(defaulted)))
                self.assertTrue(present.value)
                self.assertIs(_native_profile(owner, dacl, protected=True, directory=True), expected)
            finally:
                self.assertFalse(free(descriptor))

    def test_native_adapter_bounds_and_cleanup_with_owned_mock_memory(self):
        import ctypes
        from ctypes import wintypes
        from unittest.mock import Mock, patch
        from nexus_exchange.account_vault import _native_profile

        ptr = ctypes.c_void_p
        class User(ctypes.Structure):
            _fields_ = [('sid', ptr), ('attributes', wintypes.DWORD)]
        owner = ctypes.create_string_buffer(OWNER)
        raw = ace()
        acl = ctypes.create_string_buffer(b'\0'*8 + raw)
        kernel, security = Mock(), Mock()
        kernel.GetCurrentProcess.return_value = 1
        kernel.GetCurrentThread.return_value = -2
        security.OpenThreadToken.return_value = 0
        kernel.CloseHandle.return_value = 1
        security.IsValidSid.return_value = 1
        security.GetLengthSid.return_value = len(OWNER)
        security.IsValidAcl.return_value = 1
        def open_token(process, access, out):
            out._obj.value = 42
            return 1
        def token_info(token, kind, buffer, length, out):
            out._obj.value = ctypes.sizeof(User) + len(OWNER)
            if buffer is None:
                return 0
            user = User.from_buffer(buffer)
            address = ctypes.addressof(buffer) + ctypes.sizeof(User)
            user.sid = address
            ctypes.memmove(address, OWNER, len(OWNER))
            return 1
        def acl_info(pointer, out, length, kind):
            out._obj.count = 1
            out._obj.used = 8 + len(raw)
            out._obj.free = 0
            return 1
        def get_ace(pointer, index, out):
            out._obj.value = ctypes.addressof(acl) + 8
            return 1
        security.OpenProcessToken.side_effect = open_token
        security.IsTokenRestricted.return_value = 0
        security.GetTokenInformation.side_effect = token_info
        security.GetAclInformation.side_effect = acl_info
        security.GetAce.side_effect = get_ace
        def inspect(errors=(1008, 0, 122, 1008)):
            with patch.object(ctypes, 'WinDLL', create=True, side_effect=[kernel, security]), patch.object(
                    ctypes, 'set_last_error', create=True), patch.object(
                    ctypes, 'get_last_error', create=True, side_effect=errors):
                return _native_profile(ptr(ctypes.addressof(owner)), ptr(ctypes.addressof(acl)),
                                       protected=True, directory=False)
        self.assertIs(inspect(), True)
        kernel.CloseHandle.assert_called_once()
        kernel.CloseHandle.reset_mock()
        def outside(pointer, index, out):
            out._obj.value = 1
            return 1
        security.GetAce.side_effect = outside
        with self.assertRaises(PermissionError):
            inspect()
        kernel.CloseHandle.assert_called_once()
        security.GetAce.side_effect = get_ace
        kernel.CloseHandle.reset_mock()
        with self.assertRaises(PermissionError):
            inspect((1008, 0, 122, 5))
        kernel.CloseHandle.assert_called_once()
        kernel.CloseHandle.reset_mock()
        security.OpenProcessToken.reset_mock()
        with self.assertRaises(PermissionError):
            inspect((5,))
        security.OpenProcessToken.assert_not_called()
        kernel.CloseHandle.assert_not_called()
        security.IsTokenRestricted.return_value = 1
        with self.assertRaises(PermissionError):
            inspect((1008, 0))
        kernel.CloseHandle.assert_called_once()


class ThreadTokenTests(unittest.TestCase):
    def test_only_explicit_no_token_is_accepted(self):
        for result, error, handle, closed, allowed in (
                (0, 1008, None, 1, True),
                (0, 5, None, 1, False),
                (0, 1347, None, 1, False),
                (0, 0, None, 1, False),
                (0, 1008, 42, 1, False),
                (1, 0, 42, 1, False),
                (1, 0, 42, 0, False),
                (1, 0, None, 1, False)):
            with self.subTest(result=result, error=error, handle=handle, closed=closed):
                kernel, security = Mock(), Mock()
                kernel.GetCurrentThread.return_value = -2
                kernel.CloseHandle.return_value = closed
                def open_thread(thread, access, as_self, out):
                    self.assertEqual((thread, access, as_self), (-2, 8, True))
                    out._obj.value = handle
                    return result
                security.OpenThreadToken.side_effect = open_thread
                with patch.object(ctypes, 'set_last_error', create=True) as clear, patch.object(
                        ctypes, 'get_last_error', create=True, return_value=error):
                    if allowed:
                        self.assertIsNone(vault._require_unimpersonated_thread(kernel, security))
                    else:
                        with self.assertRaises(PermissionError):
                            vault._require_unimpersonated_thread(kernel, security)
                    clear.assert_called_once_with(0)
                self.assertEqual(kernel.CloseHandle.call_count, int(bool(result and handle)))
                if result and handle:
                    self.assertEqual(kernel.CloseHandle.call_args.args[0].value, handle)

    def test_native_query_exception_denies(self):
        kernel, security = Mock(), Mock()
        kernel.GetCurrentThread.return_value = -2
        security.OpenThreadToken.side_effect = OSError('synthetic')
        with patch.object(ctypes, 'set_last_error', create=True):
            with self.assertRaises(PermissionError):
                vault._require_unimpersonated_thread(kernel, security)
        kernel.CloseHandle.assert_not_called()


class RestrictedTokenTests(unittest.TestCase):
    def test_query_result_and_error_must_be_unambiguous(self):
        for result, error, allowed in ((0, 0, True), (1, 0, False), (0, 5, False), (0, 6, False), (None, 0, False), (False, 0, False), (0, None, False)):
            with self.subTest(result=result, error=error):
                security = Mock()
                security.IsTokenRestricted.return_value = result
                with patch.object(ctypes, 'set_last_error', create=True) as clear, patch.object(ctypes, 'get_last_error', create=True, return_value=error):
                    if allowed:
                        self.assertIsNone(vault._require_no_restricting_sids(security, 42))
                    else:
                        with self.assertRaises(PermissionError):
                            vault._require_no_restricting_sids(security, 42)
                    clear.assert_called_once_with(0)
                    security.IsTokenRestricted.assert_called_once_with(42)

    def test_native_query_exception_denies(self):
        security = Mock()
        security.IsTokenRestricted.side_effect = OSError('synthetic')
        with patch.object(ctypes, 'set_last_error', create=True):
            with self.assertRaises(PermissionError):
                vault._require_no_restricting_sids(security, 42)


class NativeTokenBufferTests(unittest.TestCase):
    def observe(self, *, overlap=False, stale=False, gap=False, trailing=False):
        from ctypes import wintypes
        ptr = ctypes.c_void_p
        class User(ctypes.Structure):
            _fields_ = [('sid', ptr), ('attributes', wintypes.DWORD)]
        raw = struct.pack('<BBHI', 0, 0, 8 + len(OWNER), vault._OWNER_ACL_FULL) + OWNER
        owner = ctypes.create_string_buffer(OWNER)
        prefix = b'\0' * (12 if gap else 8)
        acl = ctypes.create_string_buffer(prefix + raw + (b'\0'*4 if trailing else b''))
        kernel, security = Mock(), Mock()
        last = [0]
        def set_error(value):
            last[0] = value
        def open_thread(thread, access, as_self, out):
            set_error(1008)
            return 0
        def open_token(process, access, out):
            out._obj.value = 42
            set_error(122)  # successful APIs need not clear last error
            return 1
        def token_info(token, kind, buffer, length, out):
            out._obj.value = ctypes.sizeof(User) + len(OWNER)
            if buffer is None:
                if not stale:
                    set_error(122)
                return 0
            user = User.from_buffer(buffer)
            offset = ctypes.sizeof(ptr) if overlap else ctypes.sizeof(User)
            address = ctypes.addressof(buffer) + offset
            user.sid = address
            ctypes.memmove(address, OWNER, len(OWNER))
            return 1
        def acl_info(pointer, out, length, kind):
            out._obj.count = 1
            out._obj.used = len(prefix) + len(raw) + (4 if trailing else 0)
            out._obj.free = 0
            return 1
        def get_ace(pointer, index, out):
            out._obj.value = ctypes.addressof(acl) + len(prefix)
            return 1
        kernel.GetCurrentProcess.return_value = 1
        kernel.GetCurrentThread.return_value = -2
        kernel.CloseHandle.return_value = 1
        security.OpenThreadToken.side_effect = open_thread
        security.OpenProcessToken.side_effect = open_token
        security.IsTokenRestricted.return_value = 0
        security.GetTokenInformation.side_effect = token_info
        security.IsValidSid.return_value = 1
        security.GetLengthSid.return_value = len(OWNER)
        security.IsValidAcl.return_value = 1
        security.GetAclInformation.side_effect = acl_info
        security.GetAce.side_effect = get_ace
        with patch.object(ctypes, 'WinDLL', create=True, side_effect=[kernel, security]), patch.object(
                ctypes, 'set_last_error', create=True, side_effect=set_error), patch.object(
                ctypes, 'get_last_error', create=True, side_effect=lambda: last[0]):
            try:
                return vault._native_profile(ptr(ctypes.addressof(owner)), ptr(ctypes.addressof(acl)),
                                             protected=True, directory=False)
            finally:
                kernel.CloseHandle.assert_called_once()

    def test_well_formed_observation(self):
        self.assertIs(self.observe(), True)

    def test_stale_sizing_error_denies(self):
        with self.assertRaises(PermissionError):
            self.observe(stale=True)

    def test_sid_overlapping_token_header_denies(self):
        with self.assertRaises(PermissionError):
            self.observe(overlap=True)

    def test_noncontiguous_acl_observation_denies(self):
        with self.assertRaises(PermissionError):
            self.observe(gap=True)

    def test_unaccounted_acl_bytes_deny(self):
        with self.assertRaises(PermissionError):
            self.observe(trailing=True)

