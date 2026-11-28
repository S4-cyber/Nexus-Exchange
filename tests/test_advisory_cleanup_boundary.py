"""Owned fixture regressions for the final cleanup/return boundary."""
import multiprocessing
import time
import unittest
from unittest.mock import patch

from nexus_exchange import advisory_process as process
from test_advisory_process import request


class AdvisoryCleanupBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.children = {p.pid for p in multiprocessing.active_children()}

    def tearDown(self):
        self.assertEqual({p.pid for p in multiprocessing.active_children()}, self.children)

    def test_halt_during_cleanup_rejects_success(self):
        original = process._cleanup
        cleaned = False

        def cleanup(child):
            nonlocal cleaned
            original(child)
            cleaned = True

        with patch.object(process, "_cleanup", side_effect=cleanup):
            with self.assertRaises(process.ProcessDenied) as err:
                process._supervise(request(), halt_check=lambda: cleaned, timeout_ms=12000)
        self.assertEqual(err.exception.reason, "HALTED_OR_UNKNOWN")
        self.assertTrue(cleaned)

    def test_deadline_includes_cleanup(self):
        original = process._cleanup
        offset = 0

        def cleanup(child):
            nonlocal offset
            original(child)
            offset = 12_000_000_000

        with patch.object(process, "_cleanup", side_effect=cleanup), \
                patch.object(process, "monotonic_ns", side_effect=lambda: time.monotonic_ns() + offset):
            with self.assertRaises(process.ProcessDenied) as err:
                process._supervise(request(), halt_check=lambda: False, timeout_ms=12000)
        self.assertEqual(err.exception.reason, "WORKER_DEADLINE")
        self.assertEqual(offset, 12_000_000_000)

    def test_report_elapsed_includes_successful_cleanup(self):
        original = process._cleanup
        offset = 0
        start_ns = None
        cleaned_ns = None

        def clock():
            nonlocal start_ns
            now = time.monotonic_ns() + offset
            if start_ns is None:
                start_ns = now
            return now

        def cleanup(child):
            nonlocal offset, cleaned_ns
            original(child)
            offset = 1_000_000_000
            cleaned_ns = clock()

        with patch.object(process, "_cleanup", side_effect=cleanup), \
                patch.object(process, "monotonic_ns", side_effect=clock):
            result = process._supervise(request(), halt_check=lambda: False, timeout_ms=12000)
        self.assertTrue(result["child_process_completed"])
        self.assertIsNotNone(cleaned_ns)
        self.assertGreaterEqual(result["parent_elapsed_ms"], (cleaned_ns - start_ns + 999999) // 1000000)
        self.assertFalse(result["execution_eligible"])

    def test_cleanup_failure_takes_precedence_over_new_halt(self):
        original = process._cleanup
        cleaned = False

        def cleanup(child):
            nonlocal cleaned
            original(child)
            cleaned = True
            raise process.ProcessDenied("WORKER_CLEANUP_FAILED")

        with patch.object(process, "_cleanup", side_effect=cleanup):
            with self.assertRaises(process.ProcessDenied) as err:
                process._supervise(request(), halt_check=lambda: cleaned, timeout_ms=12000)
        self.assertEqual(err.exception.reason, "WORKER_CLEANUP_FAILED")
        self.assertTrue(cleaned)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    unittest.main()
