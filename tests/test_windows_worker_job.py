import ctypes
import sys
from ctypes import wintypes
import unittest
from unittest.mock import Mock

from nexus_exchange.windows_worker_job import (
    JobDenied, _Job, _wait_empty,
)


class JobPolicyTests(unittest.TestCase):
    def test_unassigned_job_cannot_be_drained(self):
        api = Mock()
        job = _Job(api, 10)
        with self.assertRaises(JobDenied):
            job.terminate()
        with self.assertRaises(JobDenied):
            job.wait_empty(100)
        api.terminate.assert_not_called()

    def test_assignment_failure_does_not_authorize_termination(self):
        api = Mock()
        api.assign.side_effect = OSError('private detail')
        job = _Job(api, 10)
        with self.assertRaises(JobDenied):
            job.assign_suspended(20)
        with self.assertRaises(JobDenied):
            job.wait_empty(100)

    def test_single_assignment_and_close(self):
        api = Mock()
        job = _Job(api, 10)
        job.assign_suspended(20)
        with self.assertRaises(JobDenied):
            job.assign_suspended(21)
        api.assign.assert_called_once_with(10, 20)
        job.close()
        job.close()
        api.close.assert_called_once_with(10)
        with self.assertRaises(JobDenied):
            job.terminate()

    def test_failed_termination_is_not_drain_evidence(self):
        api = Mock()
        api.terminate.side_effect = OSError('private detail')
        job = _Job(api, 10)
        job.assign_suspended(20)
        with self.assertRaises(JobDenied):
            job.terminate()
        with self.assertRaises(JobDenied):
            job.wait_empty(100)
        api.active.assert_not_called()

    def test_observed_empty_after_termination(self):
        api = Mock()
        api.active.return_value = 0
        job = _Job(api, 10)
        job.assign_suspended(20)
        job.terminate()
        self.assertIsNone(job.wait_empty(100))
        api.active.assert_called_once_with(10)

    def test_polling_timeout_and_clock_regression(self):
        for times in [(0, 0, 100_000_000), (10, 9)]:
            with self.subTest(times=times), self.assertRaises(JobDenied):
                _wait_empty(lambda: 1, 100, clock=Mock(side_effect=times), pause=Mock())

    def test_bad_query_and_invalid_budget_fail_closed(self):
        for value in (False, -1, None):
            with self.subTest(value=value), self.assertRaises(JobDenied):
                _wait_empty(lambda: value, 100)
        for budget in (True, 0, 5001):
            with self.subTest(budget=budget), self.assertRaises(ValueError):
                _wait_empty(lambda: 0, budget)
        with self.assertRaises(JobDenied):
            _wait_empty(Mock(side_effect=OSError('private detail')), 100)


# Test-only native adapter. Production source tripwires remain unchanged.
class _BasicLimits(ctypes.Structure):
    _fields_ = [('process_time', ctypes.c_int64), ('job_time', ctypes.c_int64),
                ('flags', wintypes.DWORD), ('min_working_set', ctypes.c_size_t),
                ('max_working_set', ctypes.c_size_t), ('active_limit', wintypes.DWORD),
                ('affinity', ctypes.c_size_t), ('priority', wintypes.DWORD),
                ('scheduling', wintypes.DWORD)]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [('basic', _BasicLimits), ('io', ctypes.c_uint64 * 6),
                ('process_memory', ctypes.c_size_t), ('job_memory', ctypes.c_size_t),
                ('peak_process_memory', ctypes.c_size_t), ('peak_job_memory', ctypes.c_size_t)]


class _Accounting(ctypes.Structure):
    _fields_ = [('times', ctypes.c_int64 * 4), ('faults', wintypes.DWORD),
                ('total', wintypes.DWORD), ('active', wintypes.DWORD),
                ('terminated', wintypes.DWORD)]


class _NativeAPI:
    def __init__(self):
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        handle, dword, boolean = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL
        pointer = ctypes.c_void_p

        def bind(name, result, *args):
            fn = getattr(kernel, name)
            fn.restype, fn.argtypes = result, args
            return fn

        self._create = bind('CreateJobObjectW', handle, pointer, wintypes.LPCWSTR)
        self._set = bind('SetInformationJobObject', boolean, handle, ctypes.c_int, pointer, dword)
        self._assign = bind('AssignProcessToJobObject', boolean, handle, handle)
        self._query = bind('QueryInformationJobObject', boolean, handle, ctypes.c_int, pointer, dword, pointer)
        self._terminate = bind('TerminateJobObject', boolean, handle, wintypes.UINT)
        self._close = bind('CloseHandle', boolean, handle)

    @staticmethod
    def _require(result):
        if not result:
            raise OSError('Windows job operation failed')

    def create(self):
        handle = self._create(None, None)  # unnamed, non-inheritable
        self._require(handle)
        limits = _ExtendedLimits()
        limits.basic.flags = 0x2000  # KILL_ON_JOB_CLOSE; no breakaway flags
        try:
            self._require(self._set(handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)))
        except Exception:
            self.close(handle)
            raise
        return handle

    def assign(self, job, process):
        self._require(self._assign(job, process))

    def active(self, job):
        info = _Accounting()
        self._require(self._query(job, 1, ctypes.byref(info), ctypes.sizeof(info), None))
        return info.active

    def terminate(self, job):
        self._require(self._terminate(job, 1))

    def close(self, job):
        self._require(self._close(job))



@unittest.skipUnless(sys.platform == 'win32', 'native Windows fixture')
class NativeJobTests(unittest.TestCase):
    def test_suspended_child_and_descendant_drained(self):
        import _winapi
        import os
        import subprocess
        import time

        # Owned, fixed synthetic process tree. No user command or credentials.
        code = ('import subprocess,sys,time; '
                'subprocess.Popen([sys.executable,"-I","-S","-c","import time; time.sleep(30)"]); '
                'time.sleep(30)')
        command = subprocess.list2cmdline([sys.executable, '-I', '-S', '-c', code])
        env = {'SystemRoot': os.environ['SystemRoot']}
        api = _NativeAPI()
        job = _Job(api, api.create())
        process = thread = None
        try:
            process, thread, _, _ = _winapi.CreateProcess(
                sys.executable, command, None, None, False, 4 | 0x08000000,
                env, None, subprocess.STARTUPINFO())
            job.assign_suspended(process)
            self.assertEqual(job.active(), 1)
            # Resume only after assignment. Native helper deliberately cannot resume.
            import ctypes
            from ctypes import wintypes
            resume = ctypes.WinDLL('kernel32', use_last_error=True).ResumeThread
            resume.argtypes = [wintypes.HANDLE]
            resume.restype = wintypes.DWORD
            self.assertEqual(resume(thread), 1)
            deadline = time.monotonic() + 8
            while job.active() < 2 and time.monotonic() < deadline:
                time.sleep(0.025)
            self.assertGreaterEqual(job.active(), 2)
            job.terminate()
            self.assertEqual(_winapi.WaitForSingleObject(process, 5000), 0)
            _winapi.CloseHandle(thread)
            thread = None
            _winapi.CloseHandle(process)
            process = None
            job.wait_empty(5000)
        finally:
            # Close kills the assigned tree even if the test failed. A process
            # that failed assignment is still suspended and is killed directly.
            try:
                job.close()
            finally:
                if process is not None:
                    try:
                        if _winapi.WaitForSingleObject(process, 0) != 0:
                            _winapi.TerminateProcess(process, 1)
                            _winapi.WaitForSingleObject(process, 5000)
                    finally:
                        _winapi.CloseHandle(process)
                if thread is not None:
                    _winapi.CloseHandle(thread)
