"""Real Windows fixture: new temporary objects only; no production ACL changes."""
import ctypes
import os
import sqlite3
import unittest
from contextlib import closing
from ctypes import wintypes
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from nexus_exchange import account_vault, owner_atomic_enrollment as enrollment
from nexus_exchange import owner_enrollment_recovery as recovery


@unittest.skipUnless(os.name == 'nt', 'native Windows protected enrollment fixture')
class NativeProtectedEnrollmentFixture(unittest.TestCase):
    def test_real_protected_storage_matching_default_owner(self):
        self._exercise_protected_storage(expect_matching_owner=True)

    def test_real_protected_storage_mismatched_default_owner(self):
        self._exercise_protected_storage(expect_matching_owner=False)

    def test_passphrase_provisioning_matching_default_owner(self):
        self._exercise_protected_storage(expect_matching_owner=True, provision=True)

    def test_passphrase_provisioning_mismatched_default_owner(self):
        self._exercise_protected_storage(expect_matching_owner=False, provision=True)

    def test_checkpoint_recovery_matching_default_owner(self):
        self._exercise_protected_storage(expect_matching_owner=True, checkpoint=True)

    def test_checkpoint_recovery_mismatched_default_owner(self):
        self._exercise_protected_storage(expect_matching_owner=False, checkpoint=True)

    def _exercise_protected_storage(self, *, expect_matching_owner, provision=False, checkpoint=False):
        # Independent token query: the default owner can be a group rather than
        # TokenUser (e.g. elevated CI). Do not change token owner or privileges.
        kernel = ctypes.WinDLL('kernel32.dll', winmode=0x800, use_last_error=True)
        security = ctypes.WinDLL('advapi32.dll', winmode=0x800, use_last_error=True)
        ptr, dword, boolean = ctypes.c_void_p, wintypes.DWORD, wintypes.BOOL
        handle_t = wintypes.HANDLE
        def api(lib, name, args, result):
            fn = getattr(lib, name)
            fn.argtypes, fn.restype = args, result
            return fn
        close = api(kernel, 'CloseHandle', [handle_t], boolean)
        free = api(kernel, 'LocalFree', [ptr], ptr)
        process = api(kernel, 'GetCurrentProcess', [], handle_t)
        open_token = api(security, 'OpenProcessToken', [handle_t, dword, ctypes.POINTER(handle_t)], boolean)
        token_info = api(security, 'GetTokenInformation',
                         [handle_t, ctypes.c_int, ptr, dword, ctypes.POINTER(dword)], boolean)
        sid_text = api(security, 'ConvertSidToStringSidW', [ptr, ctypes.POINTER(ptr)], boolean)
        token = handle_t()
        self.assertTrue(open_token(process(), 8, ctypes.byref(token)))
        try:
            def token_sid(kind):
                needed = dword()
                self.assertFalse(token_info(token, kind, None, 0, ctypes.byref(needed)))
                self.assertTrue(ctypes.sizeof(ptr) <= needed.value <= 4096)
                buffer = ctypes.create_string_buffer(needed.value)
                self.assertTrue(token_info(token, kind, buffer, len(buffer), ctypes.byref(needed)))
                sid = ptr.from_buffer(buffer)
                string = ptr()
                self.assertTrue(sid_text(sid, ctypes.byref(string)))
                try:
                    return ctypes.wstring_at(string)
                finally:
                    self.assertFalse(free(string))
            user = token_sid(1)
            default_owner = token_sid(4)
        finally:
            self.assertTrue(close(token))
        if user in ('S-1-5-18', 'S-1-5-32-544'):
            self.skipTest('ordinary owner token unavailable')
        if (default_owner == user) is not expect_matching_owner:
            self.skipTest('matching default owner unavailable' if expect_matching_owner
                          else 'mismatched default owner unavailable')

        class Attributes(ctypes.Structure):
            _fields_ = [('length', dword), ('descriptor', ptr), ('inherit', boolean)]
        convert = api(security, 'ConvertStringSecurityDescriptorToSecurityDescriptorW',
                      [wintypes.LPCWSTR, dword, ctypes.POINTER(ptr), ctypes.POINTER(dword)], boolean)
        mkdir = api(kernel, 'CreateDirectoryW', [wintypes.LPCWSTR, ctypes.POINTER(Attributes)], boolean)
        create = api(kernel, 'CreateFileW',
                     [wintypes.LPCWSTR, dword, dword, ctypes.POINTER(Attributes),
                      dword, dword, handle_t], handle_t)
        with TemporaryDirectory() as temporary:
            root = Path(temporary) / 'protected'
            path = root / 'owner-atomic.sqlite3'
            for target, flags in ((root, 'OICI'), (path, '')):
                descriptor = ptr()
                self.assertTrue(convert(f'O:{user}D:P(A;{flags};FA;;;{user})', 1,
                                        ctypes.byref(descriptor), None))
                try:
                    attrs = Attributes(ctypes.sizeof(Attributes), descriptor, False)
                    if target == root:
                        self.assertTrue(mkdir(str(root), ctypes.byref(attrs)))
                    else:
                        handle = create(str(path), 0x40000000, 0, ctypes.byref(attrs), 1, 0x80, None)
                        self.assertTrue(bool(handle) and handle != ptr(-1).value)
                        self.assertTrue(close(handle))
                finally:
                    self.assertFalse(free(descriptor))
            self.assertIs(account_vault._inspect_windows_storage_handle_dacl(
                str(root), _strict_profile=True), True)
            self.assertIs(account_vault._inspect_windows_storage_handle_dacl(
                str(path), _strict_profile=True), True)
            subject, salt, verifier = 'a' * 32, bytes(32), bytes(range(32))
            phrase = 'synthetic Windows provisioning fixture'

            def initialize():
                if checkpoint:
                    recovery._provision_recoverable_native_owner(root, subject, phrase)
                    return None, None
                if provision:
                    plan = enrollment._prepare_native_enrollment(root, subject)
                    enrollment._provision_disabled_native_owner(plan, phrase)
                    return plan.salt, enrollment.owner_passphrase._derive(phrase.encode(), plan.salt)
                enrollment._initialize_precreated_native_file(root, subject, salt, verifier)
                return salt, verifier

            # Wrap, do not replace, native inspection. A matching token must
            # reach the real journal profile; a mismatched token must deny
            # before SQLite opens the initial file.
            with mock.patch.object(account_vault, '_inspect_windows_storage_handle_dacl',
                                   wraps=account_vault._inspect_windows_storage_handle_dacl) as inspect:
                if default_owner == user:
                    salt, verifier = initialize()
                else:
                    with mock.patch.object(enrollment.sqlite3, 'connect', wraps=sqlite3.connect) as connect:
                        with self.assertRaisesRegex(PermissionError, '^OWNER_ATOMIC_ENROLLMENT_UNAVAILABLE$'):
                            initialize()
                        connect.assert_not_called()
                self.assertIn(mock.call(str(root), _strict_profile=True, _require_default_owner=True),
                              inspect.call_args_list)
                journal_call = mock.call(str(path) + '-journal', _inherited_file_profile=True)
                if default_owner == user:
                    self.assertIn(journal_call, inspect.call_args_list)
                else:
                    self.assertNotIn(journal_call, inspect.call_args_list)
                    self.assertEqual(path.read_bytes(), b'')
            for suffix in ('-journal', '-wal', '-shm'):
                self.assertFalse(path.with_name(path.name + suffix).exists())
            if default_owner == user:
                before = path.read_bytes()
                if checkpoint:
                    stored = root / 'owner-atomic.plan.dpapi'
                    original = stored.read_bytes()
                    self.assertTrue(original)
                    self.assertIsNone(recovery._review_recoverable_native_owner(root, subject, phrase))
                    self.assertEqual(stored.read_bytes(), original)
                else:
                    enrollment._reconcile_precreated_native_file(root, subject, salt, verifier)
                self.assertEqual(path.read_bytes(), before)
                with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
                    self.assertEqual(db.execute('SELECT revision, enabled FROM owner_epoch').fetchone(), (1, 0))
            else:
                self.assertFalse((root / 'owner-atomic.plan.dpapi').exists())
                with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
                    self.assertEqual(db.execute('SELECT name FROM sqlite_master').fetchall(), [])
