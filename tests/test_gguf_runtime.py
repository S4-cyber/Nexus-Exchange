"""No downloads, native workers or model data are needed for this suite."""

import ctypes
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from nexus_exchange import gguf_runtime as rt


class WorkerTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.engine = self.root / "engine"
        self.engine.mkdir()
        self.labels = ["ABSTAIN", "CHECK_COSTS"]

    def test_windows_store_is_distinct_from_the_legacy_download(self):
        win = self.root / "engine-win32"
        with patch.object(rt.sys, "platform", "win32"):
            self.assertEqual(rt.engine_directory(self.root), self.engine)
            win.mkdir()
            self.assertEqual(rt.engine_directory(self.root), win)
            with patch.object(rt, "engine_digest", return_value=rt.WINDOWS_BUNDLE):
                self.assertTrue(rt.engine_verified(win))
                self.assertFalse(rt.engine_verified(self.engine))
            with patch.object(rt, "engine_digest", return_value=rt.ENGINES["win32"][1]):
                self.assertTrue(rt.engine_verified(self.engine))
                self.assertTrue(rt.engine_verified(win))
            with patch.object(rt, "engine_digest", return_value="0" * 64):
                self.assertFalse(rt.engine_verified(win))
        with patch.object(rt.sys, "platform", "linux"):
            self.assertEqual(rt.engine_directory(self.root), self.engine)
            with patch.object(rt, "engine_digest", return_value=rt.WINDOWS_BUNDLE):
                self.assertFalse(rt.engine_verified(win))

    def test_acceleration_needs_both_the_packaged_worker_and_os_support(self):
        win = self.root / "engine-win32"
        win.mkdir()
        with patch.object(rt.sys, "platform", "win32"), patch.object(rt, "avx2_available") as cpu:
            cpu.return_value = True
            self.assertEqual(rt.worker_name(win), "llama-completion.exe")
            (win / "llama-avx2.exe").touch()
            self.assertEqual(rt.worker_name(win), "llama-avx2.exe")
            cpu.return_value = False
            self.assertEqual(rt.worker_name(win), "llama-completion.exe")
        with patch.object(rt.sys, "platform", "linux"):
            self.assertEqual(rt.worker_name(win), "llama-completion")

    def test_strict_complete_output(self):
        for suffix in (b" [end of text]\n\n\n", b" [end of text]\r\n\r\n\r\n"):
            self.assertEqual(rt.decode(b"CHECK_COSTS" + suffix, self.labels), "CHECK_COSTS")
        for raw in (
            b"",
            b"CHECK_COSTS",
            b"ABSTAIN\nCHECK_COSTS",
            b"BUY [end of text]\n\n\n",
            b"CHECK_COSTS [end of text]\n\n\nextra",
            b"x" * 5000,
            b"\xff",
        ):
            with self.subTest(raw=raw[:30]), self.assertRaises(ValueError):
                rt.decode(raw, self.labels)

    def test_windows_lock_conflict_has_a_specific_error_and_releases_on_stop(self):
        api = Mock()
        crt = Mock()
        crt.get_osfhandle.return_value = 0x123456789
        with (patch.object(rt.sys, "platform", "win32"),
              patch.dict(rt.sys.modules, {"msvcrt": crt}),
              patch.object(ctypes, "WinDLL", return_value=api, create=True),
              patch.object(ctypes, "get_last_error", create=True) as error,
              patch.object(ctypes, "WinError", side_effect=OSError, create=True) as winerror):
            api.LockFile.return_value = 0
            error.return_value = 33
            with self.assertRaises(BlockingIOError), rt.windows_lock(4):
                self.fail("second worker entered")
            winerror.assert_not_called()
            error.return_value = 6
            with self.assertRaises(OSError), rt.windows_lock(4):
                self.fail("invalid handle entered")
            winerror.assert_called_once_with(6)
            api.UnlockFile.assert_not_called()
            api.LockFile.return_value = 1
            api.UnlockFile.return_value = 1
            with self.assertRaises(InterruptedError), rt.windows_lock(4):
                raise InterruptedError()
            api.UnlockFile.assert_called_once_with(*api.LockFile.call_args.args)
            self.assertEqual(api.LockFile.call_args.args[0].value, 0x123456789)

    def test_windows_unlock_error_closes_handle_and_allows_next_request(self):
        api, crt = Mock(), Mock()
        handles = []
        fdopen = os.fdopen

        def track(*args):
            handle = fdopen(*args)
            handles.append(handle)
            return handle

        crt.get_osfhandle.return_value = 123
        api.LockFile.return_value = 1
        api.UnlockFile.side_effect = [0, 1]
        with (patch.object(rt.sys, "platform", "win32"),
              patch.dict(rt.sys.modules, {"msvcrt": crt}),
              patch.object(ctypes, "WinDLL", return_value=api, create=True),
              patch.object(ctypes, "get_last_error", return_value=6, create=True),
              patch.object(ctypes, "WinError", side_effect=OSError, create=True) as failure,
              patch.object(rt.os, "fdopen", side_effect=track)):
            with self.assertRaises(OSError) as caught, rt.exclusive(self.root):
                self.assertFalse(handles[0].closed)
            self.assertIs(type(caught.exception), OSError)
            failure.assert_called_once_with(6)
            self.assertTrue(handles[0].closed)
            with rt.exclusive(self.root):
                self.assertFalse(handles[1].closed)
            self.assertTrue(handles[1].closed)
            self.assertEqual(api.LockFile.call_count, 2)
            self.assertEqual(api.UnlockFile.call_count, 2)

    def test_shared_lock_and_stop_latch(self):
        with rt.exclusive(self.root), self.assertRaises(BlockingIOError), rt.exclusive(self.root):
            self.fail("second worker entered")
        with rt.exclusive(self.root):
            pass
        self.assertFalse(rt.stopped(self.root, lambda: False))
        self.assertTrue(rt.stopped(self.root, lambda: 0))
        self.assertTrue(rt.stopped(self.root, lambda: 1 / 0))
        (self.root / "STOP").touch()
        self.assertTrue(rt.stopped(self.root, lambda: False))

    def test_engine_identity_covers_extra_files_and_links(self):
        library = self.engine / "lib"
        library.write_bytes(b"one")
        expected = rt.engine_digest(self.engine)
        library.write_bytes(b"two")
        self.assertNotEqual(expected, rt.engine_digest(self.engine))
        library.write_bytes(b"one")
        (self.engine / "extra").touch()
        self.assertNotEqual(expected, rt.engine_digest(self.engine))
        os.link(library, self.root / "alias")
        with self.assertRaises(ValueError):
            rt.engine_digest(self.engine)

    def test_tight_cpu_budget_and_no_inherited_credentials(self):
        with patch.dict(os.environ, {"SECRET": "private", "GGML_BACKEND_PATH": "elsewhere"}):
            args, env = rt.command(self.engine, self.root / "one.gguf", "deepseek", "Data", self.labels)
        self.assertNotIn("SECRET", env)
        self.assertNotIn("GGML_BACKEND_PATH", env)
        for flag, value in (("-c", "2048"), ("-t", "2"), ("-n", "24"), ("--device", "none")):
            self.assertEqual(args[args.index(flag) + 1], value)
        for flag in ("--offline", "--no-repack", "--no-context-shift"):
            self.assertIn(flag, args)
        for payload, labels in (("x" * 4097, self.labels), ("a", ["ABSTAIN", 'X" | "Y'])):
            with self.assertRaises(ValueError):
                rt.command(self.engine, self.root / "x", "gemma", payload, labels)

    def test_worker_is_reaped_on_timeout_halt_or_bad_exit(self):
        for halt, deadline, error in (
            (True, 60, PermissionError),
            (False, -1, TimeoutError),
            (False, 60, RuntimeError),
        ):
            with patch.object(rt.subprocess, "Popen") as launch:
                child = launch.return_value
                child.communicate.return_value = (b"ABSTAIN [end of text]\n\n\n", b"")
                child.returncode = None if halt or deadline < 0 else 1
                with self.assertRaises(error):
                    rt.run_worker(["test"], {}, self.engine, lambda halt=halt: halt, seconds=deadline)
                if halt or deadline < 0:
                    child.kill.assert_called_once()
                    child.wait.assert_called_once()

    def run_process(self, code, *, seconds=5):
        args = [sys.executable, "-I", "-B", "-c", code]
        env = {"SystemRoot": os.environ["SystemRoot"]} if os.name == "nt" else {}
        return rt.run_worker(args, env, self.engine, lambda: False, seconds=seconds)

    def test_reply_limit_is_enforced_before_a_worker_exits(self):
        for count in (129, 1024 * 1024):
            code = f"import sys,time; sys.stdout.buffer.write(b'x'*{count}); sys.stdout.flush(); time.sleep(15)"
            with (self.subTest(count=count), patch.object(rt, "available_memory", return_value=10**10),
                  self.assertRaisesRegex(ValueError, "oversized response")):
                self.run_process(code, seconds=3)

    def test_read_until_eof_preserves_partial_and_exact_limit_replies(self):
        code = ("import sys,time; out=sys.stdout.buffer; out.write(b'A'*40); out.flush(); "
                "time.sleep(.25); out.write(b'B'*88)")
        with patch.object(rt, "available_memory", return_value=10**10):
            self.assertEqual(self.run_process(code), b"A" * 40 + b"B" * 88)
            self.assertEqual(self.run_process("pass"), b"")

    def test_live_pressure_reaps_the_child_and_releases_the_store(self):
        children = []
        popen = rt.subprocess.Popen

        def track(*args, **kwargs):
            child = popen(*args, **kwargs)
            children.append(child)
            return child

        with (patch.object(rt.subprocess, "Popen", side_effect=track),
              patch.object(rt, "available_memory", side_effect=[10**10, 0]),
              self.assertRaises(MemoryError), rt.exclusive(self.root)):
            self.run_process("import time; time.sleep(15)", seconds=3)
        self.assertEqual(len(children), 1)
        self.assertIsNotNone(children[0].returncode)
        stream = children[0].stdout
        self.assertTrue(stream is not None and stream.closed)
        with rt.exclusive(self.root):
            pass

    def check_late_exit(self, *, cancel):
        with (patch.object(rt.subprocess, "Popen") as launch,
              patch.object(rt, "available_memory", return_value=10**10),
              patch.object(rt, "time") as clock):
            clock.monotonic.return_value = 0
            child = launch.return_value
            child.returncode = None
            halted = Mock(return_value=False)

            def complete(*, timeout):
                self.assertLessEqual(timeout, 0.2)
                halted.return_value = cancel
                clock.monotonic.return_value = 1 if cancel else 95
                child.returncode = 0
                return 0

            child.wait.side_effect = complete
            with self.assertRaises(PermissionError if cancel else TimeoutError):
                rt.run_worker(["test"], {}, self.engine, halted)
            child.stdout.close.assert_called_once()
            child.kill.assert_not_called()

    def test_halt_racing_successful_exit_rejects_the_reply(self):
        self.check_late_exit(cancel=True)

    def test_deadline_racing_successful_exit_rejects_the_reply(self):
        self.check_late_exit(cancel=False)
