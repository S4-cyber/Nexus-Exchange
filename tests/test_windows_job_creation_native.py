"""Owned synthetic creation-time job-list fixture; never imported by runtime."""
import ctypes
from ctypes import wintypes
import os
import subprocess
import sys
import unittest

from nexus_exchange.windows_creation_admission import verify_created_member
from nexus_exchange.windows_worker_job import _Job


class _StartupInfo(ctypes.Structure):
    _fields_ = [('cb', wintypes.DWORD),
                ('reserved', wintypes.LPWSTR), ('desktop', wintypes.LPWSTR),
                ('title', wintypes.LPWSTR),
                *[(name, wintypes.DWORD) for name in (
                    'x', 'y', 'x_size', 'y_size', 'x_chars', 'y_chars',
                    'fill', 'flags')],
                ('show', wintypes.WORD), ('reserved_size', wintypes.WORD),
                ('reserved_bytes', ctypes.c_void_p),
                ('stdin', wintypes.HANDLE), ('stdout', wintypes.HANDLE),
                ('stderr', wintypes.HANDLE)]


class _StartupInfoEx(ctypes.Structure):
    _fields_ = [('startup', _StartupInfo), ('attributes', ctypes.c_void_p)]


class _ProcessInfo(ctypes.Structure):
    _fields_ = [('process', wintypes.HANDLE), ('thread', wintypes.HANDLE),
                ('pid', wintypes.DWORD), ('tid', wintypes.DWORD)]


@unittest.skipUnless(sys.platform == 'win32', 'native Windows job-list fixture')
class NativeCreationTests(unittest.TestCase):
    def test_creation_time_member_without_post_creation_assignment(self):
        self._exercise_creation(drain=False)

    def test_creation_time_member_adopted_and_drained(self):
        self._exercise_creation(drain=True)

    def test_creation_time_member_single_resume_then_drain(self):
        self._exercise_creation(drain=True, resume=True)

    def test_bound_runner_cancellation_before_resume(self):
        self._exercise_creation(drain=True, runner_mode='before')

    def test_bound_runner_cancellation_during_resume(self):
        self._exercise_creation(drain=True, runner_mode='during')

    def test_bound_runner_timeout_drains_native_member(self):
        self._exercise_creation(drain=True, runner_mode='timeout')

    def _exercise_creation(self, *, drain, resume=False, runner_mode=None):
        import _winapi
        from test_windows_worker_job import _NativeAPI

        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        ptr, dword, boolean = ctypes.c_void_p, wintypes.DWORD, wintypes.BOOL
        size = ctypes.c_size_t

        def bind(name, result, *args):
            fn = getattr(kernel, name)
            fn.restype, fn.argtypes = result, args
            return fn

        init = bind('InitializeProcThreadAttributeList', boolean, ptr, dword, dword, ctypes.POINTER(size))
        update = bind('UpdateProcThreadAttribute', boolean, ptr, dword, size, ptr, size, ptr, ptr)
        delete = bind('DeleteProcThreadAttributeList', None, ptr)
        create = bind('CreateProcessW', boolean, wintypes.LPCWSTR, wintypes.LPWSTR,
                      ptr, ptr, boolean, dword, ptr, wintypes.LPCWSTR,
                      ctypes.POINTER(_StartupInfoEx), ctypes.POINTER(_ProcessInfo))
        member = bind('IsProcessInJob', boolean, wintypes.HANDLE, wintypes.HANDLE,
                      ctypes.POINTER(boolean))

        def require(result):
            if not result:
                raise ctypes.WinError(ctypes.get_last_error())

        def contains(job, process):
            result = boolean()
            require(member(process, job, ctypes.byref(result)))
            return bool(result.value)

        api = _NativeAPI()
        job = api.create()
        info = _ProcessInfo()
        initialized = False
        buffer = None
        try:
            needed = size()
            # The first call is a documented size query that fails by design.
            init(None, 1, 0, ctypes.byref(needed))
            self.assertGreater(needed.value, 0)
            self.assertLessEqual(needed.value, 65536)
            buffer = ctypes.create_string_buffer(needed.value)
            require(init(buffer, 1, 0, ctypes.byref(needed)))
            initialized = True
            jobs = (wintypes.HANDLE * 1)(job)
            require(update(buffer, 0, 0x0002000D, jobs, ctypes.sizeof(jobs), None, None))
            startup = _StartupInfoEx()
            startup.startup.cb = ctypes.sizeof(startup)
            startup.attributes = ctypes.cast(buffer, ptr)
            command = ctypes.create_unicode_buffer(subprocess.list2cmdline(
                [sys.executable, '-I', '-S', '-c', 'import time; time.sleep(30)']))
            environment = ctypes.create_unicode_buffer('SystemRoot=' + os.environ['SystemRoot'] + '\0\0')
            # Suspended, no window, explicit Unicode environment, extended startup info.
            require(create(sys.executable, command, None, None, False,
                           0x00000004 | 0x08000000 | 0x00000400 | 0x00080000,
                           environment, None, ctypes.byref(startup), ctypes.byref(info)))
            if drain:
                lifecycle = _Job(api, job)
                lifecycle.adopt_created_member(info.process, contains=contains)
                self.assertEqual(_winapi.WaitForSingleObject(info.process, 0), 258)
                if runner_mode is not None:
                    from nexus_exchange.windows_worker_cancel import _CancellationLatch
                    from nexus_exchange.windows_worker_run import _BoundWorkerRun, WorkerRunDenied

                    latch = _CancellationLatch(lambda: False)
                    native_resume = bind('ResumeThread', dword, wintypes.HANDLE)
                    resumes = []

                    def resume_member(handle):
                        resumes.append(handle)
                        result = native_resume(handle)
                        if runner_mode == 'during':
                            latch.request()
                        return result

                    def exited_member(handle):
                        status = _winapi.WaitForSingleObject(handle, 0)
                        if status not in (0, 258):
                            raise OSError('unexpected native wait status')
                        return status == 0

                    runner = _BoundWorkerRun.bind_created_member(
                        job=lifecycle, process_handle=info.process, thread_handle=info.thread,
                        contains=contains, resume=resume_member, exited=exited_member,
                        latch=latch, timeout_ms=2000)
                    if runner_mode == 'before':
                        latch.request()
                        self.assertEqual(runner.run(approved=True), 'CANCELLED')
                        self.assertEqual(resumes, [])
                    elif runner_mode == 'during':
                        with self.assertRaisesRegex(WorkerRunDenied, 'WORKER_RUN_FAILED'):
                            runner.run(approved=True)
                        self.assertEqual(resumes, [info.thread])
                    else:
                        self.assertEqual(runner.run(approved=True), 'TIMED_OUT')
                        self.assertEqual(resumes, [info.thread])
                    self.assertEqual(_winapi.WaitForSingleObject(info.process, 0), 0)
                    self.assertEqual(lifecycle.active(), 0)
                    with self.assertRaises(WorkerRunDenied):
                        runner.run(approved=True)
                    lifecycle.close()
                    job = None
                    return
                if resume:
                    native_resume = bind('ResumeThread', dword, wintypes.HANDLE)
                    observe = lifecycle._bind_exit_observer(
                        info.process, exited=lambda h: _winapi.WaitForSingleObject(h, 0) == 0)
                    launch = lifecycle._bind_created_resume(
                        info.process, info.thread, contains=contains,
                        resume=native_resume, halt_check=lambda: False)
                    launch(approved=True)
                    self.assertEqual(_winapi.WaitForSingleObject(info.process, 0), 258)
                lifecycle.terminate()
                self.assertEqual(_winapi.WaitForSingleObject(info.process, 5000), 0)
                lifecycle.wait_empty(5000)
                observations = []
                def exited(handle):
                    observations.append(handle)
                    return _winapi.WaitForSingleObject(handle, 0) == 0
                self.assertIs(lifecycle.confirm_created_exit(info.process, exited=exited), True)
                self.assertEqual(observations, [info.process, info.process])
                if resume:
                    self.assertTrue(observe())
                lifecycle.close()
                job = None
                return
            verify_created_member(job, info.process, contains=contains, active=api.active)
            self.assertEqual(_winapi.WaitForSingleObject(info.process, 0), 258)
            # No resume or post-creation assignment: closing the only job handle
            # must end the original still-suspended process.
            api.close(job)
            job = None
            self.assertEqual(_winapi.WaitForSingleObject(info.process, 5000), 0)
        finally:
            try:
                if initialized:
                    delete(buffer)
            finally:
                try:
                    if job is not None:
                        api.close(job)
                finally:
                    try:
                        if info.process:
                            try:
                                # Closing the job requests asynchronous termination.
                                if _winapi.WaitForSingleObject(info.process, 5000) != 0:
                                    try:
                                        _winapi.TerminateProcess(info.process, 1)
                                    except PermissionError as exc:
                                        # ERROR_ACCESS_DENIED also occurs after exit.
                                        # Never accept it without the original handle signal.
                                        if (exc.winerror != 5 or
                                                _winapi.WaitForSingleObject(info.process, 5000) != 0):
                                            raise
                                    self.assertEqual(_winapi.WaitForSingleObject(info.process, 5000), 0)
                            finally:
                                _winapi.CloseHandle(info.process)
                    finally:
                        if info.thread:
                            _winapi.CloseHandle(info.thread)
