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

    def test_claimed_job_member_receives_real_ledger_staged_frame(self):
        self._exercise(cancel=False, claimed=True)

    def test_claimed_job_member_cancelled_before_resume_preserves_claim(self):
        self._exercise(cancel=True, claimed=True)

    def test_claimed_job_member_receipt_drift_during_write_drains_without_eof(self):
        self._exercise(cancel=False, claimed=True, drift=True)

    def test_admitted_job_member_receives_real_ledger_frame(self):
        self._exercise(cancel=False, claimed=True, admitted=True)

    def test_admitted_job_member_cancelled_before_resume(self):
        self._exercise(cancel=True, claimed=True, admitted=True)

    def test_admitted_job_member_claim_drift_during_write(self):
        self._exercise(cancel=False, claimed=True, drift=True, admitted=True)

    def test_scoped_native_delivery(self):
        self._exercise(cancel=False, claimed=True, admitted=True, scoped=True)

    def test_scoped_partial_creation_cleanup(self):
        self._exercise(cancel=False, claimed=True, admitted=True, scoped=True, partial=True)

    def _exercise(self, *, cancel, claimed=False, drift=False, admitted=False,
                  scoped=False, partial=False):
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
        if claimed:
            import sqlite3
            from datetime import timedelta
            from pathlib import Path
            from tempfile import TemporaryDirectory
            from nexus_exchange import advisory_launch_marker as marker
            from nexus_exchange.advisory_attempts import AdvisoryAttemptStore
            from nexus_exchange.ollama_armed import (
                initialize_dispatch_claims, inspect_armed_dispatch)
            from nexus_exchange.windows_worker_reservation import _bind_staged_claimed_member
            from test_context_packet import snapshot, NOW
            from test_advisory_current_scope_integration import refresh
            from test_local_advisory_integration import MODEL

            root = TemporaryDirectory()
            self.addCleanup(root.cleanup)
            db = sqlite3.connect(Path(root.name) / 'events.sqlite3', isolation_level=None)
            self.addCleanup(db.close)
            marker.initialize(db)
            initialize_dispatch_claims(db)
            if admitted:
                from nexus_exchange.ollama_worker_admission import initialize_worker_bindings
                from nexus_exchange.ollama_staged_admission import _create_admitted_staged_worker
                from nexus_exchange.ollama_binding_recovery import require_active_worker_binding
                from nexus_exchange.windows_worker_admitted import _bind_admitted_staged_member
                initialize_worker_bindings(db)
            store = AdvisoryAttemptStore(Path(root.name) / 'ledger.sqlite3')
            self.addCleanup(store.db.close)
            original = snapshot(held=True, reference=True)
            current_snapshot = refresh(original)
            reserved = store.reserve(original, MODEL, now=NOW, approved=True, halted=False)
            ticket = reserved['ticket']
            marker.arm(db, ticket['reservation_id'])
            frame, pin = staging.claim_and_stage_generate(db, store, ticket,
                original, current_snapshot, 'qwen3:14b', MODEL,
                now=NOW+timedelta(microseconds=100), approved=True,
                halt_check=lambda: False)
            before = db.total_changes, store.db.total_changes
            receipt = inspect_armed_dispatch(db, ticket)
            self.assertEqual(receipt['body_sha256'], pin)
            self.assertEqual(receipt['state'], 'CLAIM_RECORDED')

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
        cleanup_started = False
        cleanup_observations = []

        def cleanup_native():
            nonlocal cleanup_started
            if cleanup_started:
                raise RuntimeError('fixture cleanup already consumed')
            cleanup_started = True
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
                                    cleanup_observations.append(exited(info.process))
                                finally:
                                    _winapi.CloseHandle(info.process)
                        finally:
                            if info.thread:
                                _winapi.CloseHandle(info.thread)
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
            def create_suspended():
                require(create(sys.executable, command, None, None, True,
                               0x00000004 | 0x08000000 | 0x00000400 | 0x00080000,
                               environment, None, ctypes.byref(startup), ctypes.byref(info)))

            if scoped:
                from nexus_exchange.windows_worker_scope import _AdmittedWorkerScope

                native_resume = Mock(side_effect=resume)
                write = Mock(side_effect=writer.write_chunk)
                close_writer = Mock(side_effect=writer.close)

                def scope_create():
                    nonlocal inherited
                    create_suspended()
                    if partial:
                        raise OSError('fixture partial creation')
                    handle, inherited = inherited, None
                    _winapi.CloseHandle(handle)
                    reader.close()
                    lifecycle = _Job(api, job)
                    lifecycle.adopt_created_member(info.process, contains=contains)
                    self.assertEqual(_winapi.WaitForSingleObject(info.process, 0), 258)
                    return dict(job=lifecycle, process_handle=info.process,
                        thread_handle=info.thread, contains=contains, resume=native_resume,
                        exited=exited, timeout_ms=10000, write_chunk=write,
                        close_writer=close_writer)

                def scope_cleanup():
                    try:
                        if not partial:
                            self.assertEqual(api.active(job), 0)
                            self.assertTrue(exited(info.process))
                            self.assertEqual(_winapi.GetExitCodeProcess(info.process), 0)
                    finally:
                        try:
                            reader.close()
                        finally:
                            try:
                                writer.close()
                            finally:
                                cleanup_native()
                    return True

                scope = _AdmittedWorkerScope(create_suspended=scope_create,
                                            cleanup_owned=scope_cleanup)
                def run_scope():
                    return scope.run(marker_db=db, store=store, ticket=ticket,
                        frame=frame, expected_body_sha256=pin,
                        halt_check=lambda: False, approved=True)

                if partial:
                    with self.assertRaisesRegex(OSError, 'fixture partial creation'):
                        run_scope()
                    native_resume.assert_not_called()
                    write.assert_not_called()
                    close_writer.assert_not_called()
                else:
                    self.assertEqual(run_scope(), 'EXIT_OBSERVED')
                    native_resume.assert_called_once_with(info.thread)
                    close_writer.assert_called_once_with()
                self.assertTrue(cleanup_started)
                self.assertEqual(cleanup_observations, [True])
                self.assertTrue(reader._closed)
                self.assertTrue(writer._closed)
                with self.assertRaises(WorkerRunDenied):
                    run_scope()
                marker.require_armed(db, ticket['reservation_id'])
                store.require_reserved_ticket(ticket)
                require_active_worker_binding(db, ticket, pin)
                self.assertEqual(inspect_armed_dispatch(db, ticket), receipt)
                return

            if admitted:
                _create_admitted_staged_worker(db, store, ticket, frame, pin,
                    create_suspended=create_suspended, approved=True, halt_check=lambda: False)
                replay = Mock()
                with self.assertRaises(PermissionError):
                    _create_admitted_staged_worker(db, store, ticket, frame, pin,
                        create_suspended=replay, approved=True, halt_check=lambda: False)
                replay.assert_not_called()
                before = db.total_changes, store.db.total_changes
            else:
                create_suspended()
            handle, inherited = inherited, None
            _winapi.CloseHandle(handle)
            reader.close()
            lifecycle = _Job(api, job)
            lifecycle.adopt_created_member(info.process, contains=contains)
            self.assertEqual(_winapi.WaitForSingleObject(info.process, 0), 258)
            native_resume = Mock(side_effect=resume)
            write = Mock(side_effect=writer.write_chunk)
            close_writer = Mock(side_effect=writer.close)
            worker = dict(job=lifecycle, process_handle=info.process,
                thread_handle=info.thread, contains=contains, resume=native_resume,
                exited=exited, timeout_ms=10000)
            if admitted:
                durable_halt = Mock(return_value=False)
                runner, latch = _bind_admitted_staged_member(marker_db=db,
                    store=store, ticket=ticket, halt_check=durable_halt,
                    frame=frame, expected_body_sha256=pin, write_chunk=write,
                    close_writer=close_writer, send_timeout_ms=5000,
                    approved=True, **worker)
            elif claimed:
                durable_halt = Mock(return_value=False)
                runner, latch, inspect = _bind_staged_claimed_member(marker_db=db,
                    store=store, ticket=ticket, halt_check=durable_halt,
                    frame=frame, expected_body_sha256=pin, write_chunk=write,
                    close_writer=close_writer, send_timeout_ms=5000,
                    with_recovery=True, **worker)
                with self.assertRaises(WorkerRunDenied):
                    inspect()
            else:
                latch = _CancellationLatch(lambda: False)
                runner = _BoundWorkerRun.bind_created_member(latch=latch, **worker)
                runner._attach_staged_send(frame=frame, ticket=ticket, expected_body_sha256=pin,
                    write_chunk=write, close_writer=close_writer, timeout_ms=5000)
            changed = []
            if drift:
                def write_then_change(chunk):
                    count = writer.write_chunk(chunk)
                    if count is not None:
                        db.execute('UPDATE main.advisory_dispatch_v1 SET body_sha256=? '
                                   'WHERE reservation_id=?', ('f'*64, ticket['reservation_id']))
                        changed.append(count)
                    return count
                write.side_effect = write_then_change
            if cancel:
                latch.request()
                self.assertEqual(runner.run(approved=True), 'CANCELLED')
                native_resume.assert_not_called()
                write.assert_not_called()
                close_writer.assert_not_called()
            elif drift:
                with self.assertRaises(WorkerRunDenied):
                    runner.run(approved=True)
                native_resume.assert_called_once_with(info.thread)
                self.assertEqual(len(changed), 1)
                self.assertGreater(changed[0], 0)
                self.assertTrue(latch.halted())
                close_writer.assert_not_called()
                self.assertFalse(writer._closed)
            else:
                self.assertEqual(runner.run(approved=True), 'EXIT_OBSERVED')
                native_resume.assert_called_once_with(info.thread)
                self.assertEqual(_winapi.GetExitCodeProcess(info.process), 0)
                self.assertTrue(writer._closed)
                close_writer.assert_called_once_with()
            runner._require_drained()
            self.assertEqual(lifecycle.active(), 0)
            self.assertTrue(exited(info.process))
            if admitted:
                marker.require_armed(db, ticket['reservation_id'])
                store.require_reserved_ticket(ticket)
                after_receipt = inspect_armed_dispatch(db, ticket)
                if drift:
                    with self.assertRaises(PermissionError):
                        require_active_worker_binding(db, ticket, pin)
                    self.assertEqual(after_receipt, dict(receipt, body_sha256='f'*64))
                    self.assertEqual((db.total_changes, store.db.total_changes),
                                     (before[0]+1, before[1]))
                else:
                    require_active_worker_binding(db, ticket, pin)
                    self.assertEqual(after_receipt, receipt)
                    self.assertEqual((db.total_changes, store.db.total_changes), before)
            elif claimed:
                marker.require_armed(db, ticket['reservation_id'])
                store.require_reserved_ticket(ticket)
                after_receipt = inspect_armed_dispatch(db, ticket)
                # A cooperative cancellation is not a durable halt. Recovery
                # is read-only, owner-bound and available only after drain.
                with self.assertRaises(PermissionError):
                    inspect()
                durable_halt.return_value = True
                if drift:
                    with self.assertRaises(PermissionError):
                        inspect()
                else:
                    report = inspect()
                    self.assertEqual(report['body_sha256'], pin)
                    self.assertEqual(report['reservation_id'], ticket['reservation_id'])
                    self.assertEqual(report['ledger_state'], 'RESERVED')
                    self.assertEqual(report['claim_state'], 'CLAIM_RECORDED')
                    self.assertIs(report['requires_reconciliation'], True)
                    for flag in ('dispatch_permitted', 'worker_drained', 'clear_permitted',
                                 'retry_permitted', 'external_authority'):
                        self.assertIs(report[flag], False)
                if drift:
                    self.assertEqual(after_receipt, dict(receipt, body_sha256='f'*64))
                    self.assertEqual((db.total_changes, store.db.total_changes),
                                     (before[0]+1, before[1]))
                else:
                    self.assertEqual(after_receipt, receipt)
                    self.assertEqual((db.total_changes, store.db.total_changes), before)
            with self.assertRaises(WorkerRunDenied):
                runner.run(approved=True)
        finally:
            if not cleanup_started:
                cleanup_native()
