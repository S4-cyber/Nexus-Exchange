"""Regression tests for the offline Windows test runner."""
import io
from pathlib import Path
import unittest

from tools import dev_checks as checks


class DevChecks(unittest.TestCase):
    def test_schedule_is_order_independent_and_balances_slow_modules(self):
        times = dict(a=100, b=60, c=50, d=50, e=40, g=100)
        plan = checks.schedule(times, 4)
        self.assertEqual(plan, checks.schedule(dict(reversed(list(times.items()))), 4))
        self.assertEqual(set(times), set(plan))
        for index in range(4):
            self.assertEqual(sum(times[k] for k, v in plan.items() if v == index), 100)

    def test_invalid_work_never_returns_success(self):
        for times, count in [({}, 1), (dict(x=1), 2), (dict(x=1), True),
                             (dict(x=0), 1), (dict(x=-1), 1)]:
            with self.assertRaises(ValueError):
                checks.schedule(times, count)
        with self.assertRaises(ValueError):
            checks.select([], 0, 1)
        with self.assertRaises(ValueError):
            checks.select([self], 1, 1)
        with self.assertRaises(ValueError):
            checks.select([self, self], 0, 1)

    def test_real_discovery_partitions_every_test_once_and_keeps_modules_together(self):
        cases = checks.discover()
        actual = []
        seen = set()
        for i in range(4):
            selected = checks.select(cases, i, 4)
            modules = {type(test).__module__ for test in selected}
            self.assertTrue(seen.isdisjoint(modules))
            seen.update(modules)
            actual.extend(map(id, selected))
        self.assertCountEqual(actual, list(map(id, cases)))

    def test_failure_is_preserved_and_timing_recorded(self):
        class Failure(unittest.TestCase):
            def runTest(self):
                self.fail('synthetic')
        result = checks.execute([Failure()], stream=io.StringIO())
        self.assertFalse(result.wasSuccessful())
        self.assertIn(__name__, result.module_seconds)

    def test_packaging_inputs_and_workflow_dependencies(self):
        root = Path(__file__).resolve().parents[1]
        checks.preflight(root)
        with self.assertRaises(ValueError):
            checks.preflight(root / 'tests')
        workflow = (root / '.github/workflows/windows-preview.yml').read_text()
        self.assertIn('shard: [0, 1, 2, 3]', workflow)
        self.assertIn('needs: regression', workflow)
        self.assertIn('python -m tools.dev_checks --shard ${{ matrix.shard }} --count 4', workflow)
        self.assertIn('fail-fast: false', workflow)
        self.assertIn('python desktop.py --gui-self-test', workflow)
        self.assertIn('--require-recovery-smoke --strict-directory', workflow)
