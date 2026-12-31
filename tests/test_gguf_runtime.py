"""No downloads, native workers or model data are needed for this suite."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexus_exchange import gguf_runtime as rt


class WorkerTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.engine = self.root / "engine"
        self.engine.mkdir()
        self.labels = ["ABSTAIN", "CHECK_COSTS"]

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

    def test_shared_lock_and_stop_latch(self):
        with rt.exclusive(self.root), self.assertRaises(OSError), rt.exclusive(self.root):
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
