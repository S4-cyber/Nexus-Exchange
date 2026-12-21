"""Balance whole scheduling units with pytest-split and run all native shards."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]


class Unit(NamedTuple):
    nodeid: str

    def __str__(self):
        # least_duration sorts equal-duration items by str(item).
        return self.nodeid


def validate(groups, expected, count):
    if len(groups) != count or any(not group.selected for group in groups):
        raise ValueError("Incomplete pytest-split plan")
    slots = {}
    for index, group in enumerate(groups):
        for unit in group.selected:
            if unit.nodeid in slots:
                raise ValueError("Duplicate scheduling unit")
            slots[unit.nodeid] = index
    if slots != expected:
        raise ValueError("pytest-split and the native scheduler disagree")
    return slots


def split_plan(weights, count, expected):
    # Keep this optional import out of application and standard test paths.
    from pytest_split.algorithms import Algorithms
    groups = Algorithms.least_duration.value(count, [Unit(name) for name in weights], weights)
    return validate(groups, expected, count)


def policy():
    from tools.dev_checks import SLOW_MODULES, schedule
    return SLOW_MODULES, schedule


def run_worker(index, count):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    # A local filter or plugin could silently deselect tests in every worker.
    env.pop("PYTEST_ADDOPTS", None)
    env.pop("PYTEST_PLUGINS", None)
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    args = ["tools.dev_checks", "--shard", str(index), "--count", str(count),
            "--use-pytest-split"]
    result = subprocess.run([sys.executable, "-B", "-m", *args], cwd=ROOT, env=env)
    print(f"Worker {index + 1}/{count} exited {result.returncode}", flush=True)
    return result.returncode


def execute(workers):
    if type(workers) is not int or not 2 <= workers <= 8:
        raise ValueError("Choose 2 to 8 workers")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        jobs = [pool.submit(run_worker, index, workers) for index in range(workers)]
        statuses = [job.result() for job in jobs]
    return int(any(statuses))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, choices=range(2, 9), default=2)
    parser.add_argument("--plan", action="store_true", help="Verify placement without running tests")
    args = parser.parse_args()
    weights, native = policy()
    try:
        slots = split_plan(weights, args.workers, native(weights, args.workers))
    except ImportError as exc:
        parser.error(f"{exc}. Install the development requirements in tools/split.txt")
    loads = [0] * args.workers
    for name, index in slots.items():
        loads[index] += weights[name]
    print(f"pytest-split verified {len(slots)} timed groups. Relative weights {loads}. "
          "Untimed tests still use the native stable assignment.", flush=True)
    return 0 if args.plan else execute(args.workers)


if __name__ == "__main__":
    sys.exit(main())
