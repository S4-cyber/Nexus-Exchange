import unittest
from unittest.mock import Mock

from nexus_exchange.windows_worker_cleanup import CleanupDenied, assign_or_abort


class CleanupTests(unittest.TestCase):
    def test_success_never_terminates(self):
        assign, terminate, wait = Mock(), Mock(), Mock()
        assign_or_abort(17, assign=assign, terminate=terminate, wait_exited=wait)
        assign.assert_called_once_with(17)
        terminate.assert_not_called()
        wait.assert_not_called()

    def test_failure_terminates_and_observes_exit_but_denies_admission(self):
        calls = []
        def assign(handle):
            calls.append(('assign', handle))
            raise OSError('private detail')
        def terminate(handle):
            calls.append(('terminate', handle))
        def wait(handle, ms):
            calls.append(('wait', handle, ms))
            return True
        with self.assertRaisesRegex(CleanupDenied, '^ASSIGNMENT_FAILED_CHILD_EXIT_OBSERVED$'):
            assign_or_abort(17, assign=assign, terminate=terminate, wait_exited=wait)
        self.assertEqual(calls, [('assign', 17), ('terminate', 17), ('wait', 17, 5000)])

    def test_unknown_exit_never_reports_cleanup(self):
        for result in (False, None, 1, 'yes'):
            with self.subTest(result=result), self.assertRaisesRegex(CleanupDenied, '^CHILD_EXIT_UNCONFIRMED$'):
                assign_or_abort(17, assign=Mock(side_effect=OSError()),
                                terminate=Mock(), wait_exited=Mock(return_value=result))

    def test_termination_exception_still_observes_exit(self):
        wait = Mock(return_value=True)
        with self.assertRaisesRegex(CleanupDenied, '^ASSIGNMENT_FAILED_CHILD_EXIT_OBSERVED$'):
            assign_or_abort(17, assign=Mock(side_effect=OSError()),
                            terminate=Mock(side_effect=OSError()), wait_exited=wait)
        wait.assert_called_once_with(17, 5000)

    def test_wait_exception_redacted(self):
        with self.assertRaisesRegex(CleanupDenied, '^CHILD_EXIT_UNCONFIRMED$'):
            assign_or_abort(17, assign=Mock(side_effect=OSError()),
                            terminate=Mock(), wait_exited=Mock(side_effect=OSError('private detail')))

    def test_invalid_handles_and_budgets_do_not_call_adapter(self):
        assign, terminate, wait = Mock(), Mock(), Mock()
        for handle, budget in ((True, 5), (0, 5), (17, True), (17, 0), (17, 5001)):
            with self.subTest(handle=handle, budget=budget), self.assertRaises(ValueError):
                assign_or_abort(handle, assign=assign, terminate=terminate,
                                wait_exited=wait, timeout_ms=budget)
        assign.assert_not_called()
        terminate.assert_not_called()
        wait.assert_not_called()


import sys


@unittest.skipUnless(sys.platform == 'win32', 'native Windows fixture')
class NativeCleanupTests(unittest.TestCase):
    def test_failed_assignment_aborts_owned_suspended_child(self):
        import _winapi
        import os
        import subprocess

        command = subprocess.list2cmdline([sys.executable, '-I', '-S', '-c', 'import time; time.sleep(30)'])
        process, thread, _, _ = _winapi.CreateProcess(
            sys.executable, command, None, None, False, 4 | 0x08000000,
            {'SystemRoot': os.environ['SystemRoot']}, None, subprocess.STARTUPINFO())
        try:
            with self.assertRaisesRegex(CleanupDenied, '^ASSIGNMENT_FAILED_CHILD_EXIT_OBSERVED$'):
                assign_or_abort(process, assign=Mock(side_effect=OSError()),
                                terminate=lambda h: _winapi.TerminateProcess(h, 1),
                                wait_exited=lambda h, ms: _winapi.WaitForSingleObject(h, ms) == 0)
            self.assertEqual(_winapi.WaitForSingleObject(process, 0), 0)
        finally:
            try:
                if _winapi.WaitForSingleObject(process, 0) != 0:
                    _winapi.TerminateProcess(process, 1)
                    _winapi.WaitForSingleObject(process, 5000)
            finally:
                _winapi.CloseHandle(thread)
                _winapi.CloseHandle(process)

    def test_job_owner_abrupt_exit_kills_owned_fixture(self):
        import os
        from pathlib import Path
        import subprocess

        # Outer harness owns a finite-lived worker and can always clean it up.
        # Controller alone owns the unnamed, non-inheritable job handle.
        tests = Path(__file__).resolve().parent
        controller = (
            'import sys,os,_winapi; '
            'sys.path[:0]=[sys.argv[1],sys.argv[2]]; '
            'from test_windows_worker_job import _NativeAPI; '
            'api=_NativeAPI(); job=api.create(); '
            'child=_winapi.OpenProcess(0x101,False,int(sys.argv[3])); '
            'api.assign(job,child); assert api.active(job)==1; '
            'print("assigned",flush=True); os._exit(73)'
        )
        env = {'SystemRoot': os.environ['SystemRoot']}
        worker = subprocess.Popen([sys.executable, '-I', '-S', '-c', 'import time; time.sleep(30)'],
                                  env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL)
        try:
            self.assertIsNone(worker.poll())
            result = subprocess.run([sys.executable, '-I', '-S', '-c', controller,
                                     str(tests.parent), str(tests), str(worker.pid)],
                                    env=env, capture_output=True, timeout=10, check=False)
            self.assertEqual(result.returncode, 73)
            self.assertEqual(result.stdout.strip(), b'assigned')
            self.assertNotEqual(worker.wait(timeout=5), 0)
        finally:
            if worker.poll() is None:
                worker.kill()
            worker.wait(timeout=5)
