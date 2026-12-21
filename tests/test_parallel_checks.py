"""The optional planner must agree with the dependency-free CI scheduler."""
import unittest
from importlib.util import find_spec
from types import SimpleNamespace
from unittest.mock import patch

from tools import parallel_checks as runner


class ParallelChecks(unittest.TestCase):
    def test_reject_missing_repeated_reassigned_or_empty_groups(self):
        def groups(*names):
            return [SimpleNamespace(selected=[runner.Unit(n) for n in group])
                    for group in names]
        plan = {"a": 0, "b": 1}
        self.assertEqual(runner.validate(groups("a", "b"), plan, 2), plan)
        for case in (groups("a"), groups("ab", ""), groups("a", "ba"),
                     groups("a", "c"), groups("b", "a"), groups("a", "b", "")):
            with self.assertRaises(ValueError):
                runner.validate(case, plan, 2)

    def test_real_split_matches_native_for_all_supported_worker_counts(self):
        weights, native = runner.policy()
        if not find_spec("pytest_split"):
            with self.assertRaises(ModuleNotFoundError):
                runner.split_plan(weights, 2, native(weights, 2))
            return
        for workers in range(2, 9):
            self.assertEqual(runner.split_plan(weights, workers, native(weights, workers)),
                             native(weights, workers))

    def test_worker_failure_is_fatal_and_no_worker_is_omitted(self):
        with patch.object(runner, "run_worker", side_effect=[0, 1, 0]) as worker:
            self.assertEqual(runner.execute(3), 1)
            self.assertCountEqual([c.args for c in worker.call_args_list],
                                  [(0, 3), (1, 3), (2, 3)])
        with patch.object(runner, "run_worker", return_value=0):
            self.assertEqual(runner.execute(2), 0)

    def test_reject_unbounded_worker_counts(self):
        for value in (True, 1, 9, 2.0):
            with self.assertRaises(ValueError):
                runner.execute(value)
