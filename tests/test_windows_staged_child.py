"""Owned synthetic staged delivery; no runtime launcher or model access."""
import os
import subprocess
import sys
import unittest
from hashlib import sha256


_CHILD = '''import os, sys, hashlib, time
mode, raw_handle, expected, size = sys.argv[1:]
fd = int(raw_handle)
if mode == 'handle':
    import msvcrt
    fd = msvcrt.open_osfhandle(fd, os.O_RDONLY | os.O_BINARY)
elif os.name == 'nt':
    import msvcrt
    msvcrt.setmode(fd, os.O_BINARY)
os.set_blocking(fd, False)
size = int(size)
end = time.monotonic() + 8
seen = 0
h = hashlib.sha256()
while time.monotonic() < end:
    try:
        chunk = os.read(fd, 4096)
    except BlockingIOError:
        time.sleep(0.005)
        continue
    if not chunk:
        sys.exit(0 if seen == size and h.hexdigest() == expected else 2)
    seen += len(chunk)
    if seen > size:
        sys.exit(3)
    h.update(chunk)
sys.exit(4)
'''
_SUPPORTED = os.name == 'posix' or (os.name == 'nt' and sys.version_info >= (3, 12))


@unittest.skipUnless(_SUPPORTED, 'nonblocking fixture runtime required')
class ChildDigestControls(unittest.TestCase):
    def test_fixed_verifier_distinguishes_exact_corrupt_short_and_long_streams(self):
        expected = bytes(range(256)) * 256
        env = {'SystemRoot': os.environ['SystemRoot']} if os.name == 'nt' else {}
        for data, code in ((expected, 0), (b'x' + expected[1:], 2),
                           (expected[:-1], 2), (expected + b'x', 3)):
            with self.subTest(code=code, size=len(data)):
                result = subprocess.run([sys.executable, '-I', '-S', '-c', _CHILD,
                    'fd', '0', sha256(expected).hexdigest(), str(len(expected))],
                    input=data, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    close_fds=True, env=env, timeout=12)
                self.assertEqual(result.returncode, code)


@unittest.skipUnless(sys.platform == 'win32' and _SUPPORTED, 'native Windows staged fixture')
class NativeStagedChildTests(unittest.TestCase):
    def test_created_job_member_receives_exact_staged_frame_and_eof(self):
        self._exercise(cancel=False)

    def test_created_job_member_cancelled_before_resume_transfers_nothing(self):
        self._exercise(cancel=True)

    def _exercise(self, *, cancel):
        import ctypes
        from ctypes import wintypes
        import msvcrt
        import _winapi
        from unittest.mock import Mock
        from test_windows_job_creation_native import _StartupInfoEx, _ProcessInfo
        from test_windows_worker_job import _NativeAPI
        from nexus_exchange import ollama_staging as staging
        from nexus_exchange.ollama_stage_pipe import _create_owned_pipe_pair
        from nexus_exchange.windows_worker_job import _Job
        from nexus_exchange.windows_worker_cancel import _CancellationLatch
        from nexus_exchange.windows_worker_run import _BoundWorkerRun, WorkerRunDenied

        ticket = dict(plan_id='a'*64, reservation_id='b'*64,
                      request_sha256='c'*64, attempt=1)
        body = bytes(range(256)) * 256
        pin = sha256(body).hexdigest()
        frame = staging._frame(staging._ticket_prefix(ticket), body, pin)
        reader, writer = _create_owned_pipe_pair()
        self.addCleanup(reader.close)
        self.addCleanup(writer.close)
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        ptr, dword, boolean = ctypes.c_void_p, wintypes.DWORD, wintypes.BOOL
        size = ctypes.c_size_t

        def bind(name, result, *args):
            fn = getattr(kernel, name)
            fn.restype, fn.argtypes = result, args
            return fn

        def require(result):
            if not result:
                raise ctypes.WinError(ctypes.get_last_error())

        init = bind('InitializeProcThreadAttributeList', boolean, ptr, dword, dword, ctypes.POINTER(size))
        update = bind('UpdateProcThreadAttribute', boolean, ptr, dword, size, ptr, size, ptr, ptr)
        delete = bind('DeleteProcThreadAttributeList', None, ptr)
        create = bind('CreateProcessW', boolean, wintypes.LPCWSTR, wintypes.LPWSTR,
                      ptr, ptr, boolean, dword, ptr, wintypes.LPCWSTR,
                      ctypes.POINTER(_StartupInfoEx), ctypes.POINTER(_ProcessInfo))
        member = bind('IsProcessInJob', boolean, wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(boolean))
        resume = bind('ResumeThread', dword, wintypes.HANDLE)

        def contains(job, process):
            found = boolean()
            require(member(process, job, ctypes.byref(found)))
            return bool(found.value)

        def exited(handle):
            status = _winapi.WaitForSingleObject(handle, 0)
            if status not in (0, 258):
                raise OSError('unexpected fixture wait status')
            return status == 0

        api = _NativeAPI()
        job = api.create()
        info = _ProcessInfo()
        inherited = None
        initialized = False
        try:
            # Only a temporary duplicate of the read end is inheritable. The
            # original private endpoints and job are never made inheritable.
            current = _winapi.GetCurrentProcess()
            inherited = _winapi.DuplicateHandle(current, msvcrt.get_osfhandle(reader._fd),
                current, 0, True, _winapi.DUPLICATE_SAME_ACCESS)
            self.assertTrue(os.get_handle_inheritable(inherited))
            self.assertFalse(os.get_inheritable(reader._fd))
            self.assertFalse(os.get_inheritable(writer._fd))
            self.assertFalse(os.get_handle_inheritable(job))
            needed = size()
            init(None, 2, 0, ctypes.byref(needed))
            self.assertGreater(needed.value, 0)
            self.assertLessEqual(needed.value, 65536)
            buffer = ctypes.create_string_buffer(needed.value)
            require(init(buffer, 2, 0, ctypes.byref(needed)))
            initialized = True
            jobs = (wintypes.HANDLE * 1)(job)
            handles = (wintypes.HANDLE * 1)(inherited)
            require(update(buffer, 0, 0x0002000D, jobs, ctypes.sizeof(jobs), None, None))
            require(update(buffer, 0, 0x00020002, handles, ctypes.sizeof(handles), None, None))
            startup = _StartupInfoEx()
            startup.startup.cb = ctypes.sizeof(startup)
            startup.attributes = ctypes.cast(buffer, ptr)
            command = ctypes.create_unicode_buffer(subprocess.list2cmdline([
                sys.executable, '-I', '-S', '-c', _CHILD, 'handle', str(inherited),
                sha256(frame).hexdigest(), str(len(frame))]))
            environment = ctypes.create_unicode_buffer('SystemRoot=' + os.environ['SystemRoot'] + '\0\0')
            require(create(sys.executable, command, None, None, True,
                           0x00000004 | 0x08000000 | 0x00000400 | 0x00080000,
                           environment, None, ctypes.byref(startup), ctypes.byref(info)))
            handle, inherited = inherited, None
            _winapi.CloseHandle(handle)
            reader.close()
            lifecycle = _Job(api, job)
            lifecycle.adopt_created_member(info.process, contains=contains)
            self.assertEqual(_winapi.WaitForSingleObject(info.process, 0), 258)
            latch = _CancellationLatch(lambda: False)
            native_resume = Mock(side_effect=resume)
            write = Mock(side_effect=writer.write_chunk)
            runner = _BoundWorkerRun.bind_created_member(job=lifecycle,
                process_handle=info.process, thread_handle=info.thread, contains=contains,
                resume=native_resume, exited=exited, latch=latch, timeout_ms=10000)
            runner._attach_staged_send(frame=frame, ticket=ticket, expected_body_sha256=pin,
                write_chunk=write, close_writer=writer.close, timeout_ms=5000)
            if cancel:
                latch.request()
                self.assertEqual(runner.run(approved=True), 'CANCELLED')
                native_resume.assert_not_called()
                write.assert_not_called()
            else:
                self.assertEqual(runner.run(approved=True), 'EXIT_OBSERVED')
                native_resume.assert_called_once_with(info.thread)
                self.assertEqual(_winapi.GetExitCodeProcess(info.process), 0)
                self.assertTrue(writer._closed)
            runner._require_drained()
            self.assertEqual(lifecycle.active(), 0)
            self.assertTrue(exited(info.process))
            with self.assertRaises(WorkerRunDenied):
                runner.run(approved=True)
        finally:
            try:
                if initialized:
                    delete(buffer)
            finally:
                try:
                    if inherited is not None:
                        _winapi.CloseHandle(inherited)
                finally:
                    try:
                        api.close(job)
                    finally:
                        try:
                            if info.process:
                                try:
                                    if _winapi.WaitForSingleObject(info.process, 5000) != 0:
                                        try:
                                            _winapi.TerminateProcess(info.process, 1)
                                        except PermissionError as exc:
                                            if exc.winerror != 5 or _winapi.WaitForSingleObject(info.process, 5000) != 0:
                                                raise
                                        self.assertEqual(_winapi.WaitForSingleObject(info.process, 5000), 0)
                                finally:
                                    _winapi.CloseHandle(info.process)
                        finally:
                            if info.thread:
                                _winapi.CloseHandle(info.thread)
