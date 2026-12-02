"""Pre-launch work consumes the same budget as the owned synthetic child."""
import multiprocessing
import time
import unittest
from unittest.mock import Mock, patch

from nexus_exchange import advisory_process as process
from test_advisory_process import request


class AdvisoryPreflightBudgetTests(unittest.TestCase):
    def test_request_validation_exhaustion_never_allocates_ipc(self):
        encode = process._request_bytes
        offset = 0

        def slow_encode(value):
            nonlocal offset
            raw = encode(value)
            offset = 12_000_000_000
            return raw

        with patch.object(process, "_request_bytes", side_effect=slow_encode), \
                patch.object(process, "monotonic_ns", side_effect=lambda: time.monotonic_ns() + offset), \
                patch.object(process.multiprocessing, "get_context") as context:
            with self.assertRaises(process.ProcessDenied) as err:
                process._supervise(request(), halt_check=lambda: False, timeout_ms=12000)
        self.assertEqual(err.exception.reason, "WORKER_DEADLINE")
        context.assert_not_called()

    def test_setup_exhaustion_closes_unstarted_child(self):
        child = Mock(pid=None)
        offset = 0
        context = Mock()

        def construct(**kwargs):
            nonlocal offset
            offset = 12_000_000_000
            return child

        context.Process.side_effect = construct
        with patch.object(process.multiprocessing, "get_context", return_value=context), \
                patch.object(process, "monotonic_ns", side_effect=lambda: time.monotonic_ns() + offset):
            with self.assertRaises(process.ProcessDenied) as err:
                process._supervise(request(), halt_check=lambda: False, timeout_ms=12000)
        self.assertEqual(err.exception.reason, "WORKER_DEADLINE")
        child.start.assert_not_called()
        child.close.assert_called_once_with()

    def test_clock_regression_before_ipc_denies_launch(self):
        with patch.object(process, "monotonic_ns", side_effect=[10, 9]), \
                patch.object(process.multiprocessing, "get_context") as context:
            with self.assertRaises(process.ProcessDenied) as err:
                process._supervise(request(), halt_check=lambda: False, timeout_ms=12000)
        self.assertEqual(err.exception.reason, "WORKER_DEADLINE")
        context.assert_not_called()

    def test_success_elapsed_includes_setup_with_real_child(self):
        context = multiprocessing.get_context("spawn")
        allocate = context.RawArray
        offset = 0
        children = {p.pid for p in multiprocessing.active_children()}

        def slow_allocate(*args):
            nonlocal offset
            value = allocate(*args)
            offset = 1_000_000_000
            return value

        with patch.object(process.multiprocessing, "get_context", return_value=context), \
                patch.object(context, "RawArray", side_effect=slow_allocate), \
                patch.object(process, "monotonic_ns", side_effect=lambda: time.monotonic_ns() + offset):
            result = process._supervise(request(), halt_check=lambda: False, timeout_ms=12000)
        self.assertGreaterEqual(result["parent_elapsed_ms"], 1000)
        self.assertIs(result["execution_eligible"], False)
        self.assertEqual({p.pid for p in multiprocessing.active_children()}, children)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    unittest.main()
