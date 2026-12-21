"""Run Exchange unittest cases offline, preserving module and class fixtures."""
import argparse
from hashlib import sha256
from collections import Counter
from pathlib import Path
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]

# Approximate tenths of a second. Refresh the 15 slowest modules per
# worker from Windows run 50337043008, retaining estimates from 50096223171
# for modules below the reporting cutoff. New modules still run.
SLOW_MODULES = {
    "test_advisory_attempts": 18,
    "test_advisory_launch_marker": 19,
    "test_advisory_ledger_integration": 11,
    "test_advisory_process": 11,
    "test_archive_admission": 20,
    "test_archive_canonical_capacity": 26,
    "test_atlas_retention_controls": 10,
    "test_atlas_sec_candidate": 16,
    "test_atlas_sec_provider_integration": 12,
    "test_atlas_workspace": 10,
    "test_browser_process": 13,
    "test_browser_process_runtime": 22,
    "test_browser_runtime": 19,
    "test_cashflow_projection": 53,
    "test_checklist_store": 19,
    "test_correspondence_thread": 175,
    "test_council_attempts": 25,
    "test_council_audit": 59,
    "test_council_coordinator": 20,
    "test_council_corporate_runtime_integration": 59,
    "test_council_runtime_recovery": 68,
    "test_council_workspace": 84,
    "test_cycle_backup_archive": 17,
    "test_cycle_continuity": 87,
    "test_cycle_history": 13,
    "test_database_backup": 144,
    "test_deliverable_files": 40,
    "test_deliverable_obligations": 83,
    "test_desktop_owner_recovery": 407,
    "test_digital_deliverable": 222,
    "test_discovery_history": 29,
    "test_engagement": 24,
    "test_evidence_workspace": 25,
    "test_finance_workspace": 58,
    "test_genesis_diagnostic": 295,
    "test_history_reservation": 11,
    "test_launch_acceptance": 39,
    "test_lead_process_scope": 11,
    "test_lead_store": 31,
    "test_live_activity": 21,
    "test_native_scout_starter": 20,
    "test_neon_visuals": 13,
    "test_obligation_workspace": 34,
    "test_ollama_binding_recovery": 16,
    "test_ollama_dispatch_recovery": 11,
    "test_ollama_recovery_integration": 14,
    "test_ollama_worker_admission": 11,
    "test_operator_drafts": 10,
    "test_operator_lifecycle": 11,
    "test_operator_recipients": 16,
    "test_operator_scenario_integration": 90,
    "test_operator_workflow": 37,
    "test_operator_workspace": 24,
    "test_owner_atomic_provisioning": 81,
    "test_owner_enrollment": 57,
    "test_owner_enrollment_recovery": 78,
    "test_owner_login_claim_integrity": 10,
    "test_owner_login_claims": 14,
    "test_owner_passphrase": 227,
    "test_owner_passphrase_epoch": 67,
    "test_owner_passphrase_storage": 31,
    "test_owner_review_coordinator": 14,
    "test_owner_rfq_review": 284,
    "test_owner_runtime_actual": 164,
    "test_owner_runtime_passphrase": 281,
    "test_owner_runtime_review": 73,
    "test_owner_store_close": 33,
    "test_owner_verify": 22,
    "test_owner_verify_checkout": 60,
    "test_owner_verify_index_modes": 36,
    "test_owner_verify_replacement": 32,
    "test_publication_recovery": 11,
    "test_quote_history": 19,
    "test_quote_runtime": 50,
    "test_quote_workspace": 169,
    "test_ranking_workspace": 23,
    "test_recipient_evidence_check": 186,
    "test_release_security": 13,
    "test_report_digest": 10,
    "test_runtime_advisory_process": 64,
    "test_runtime_advisory_recovery": 14,
    "test_runtime_guard": 79,
    "test_runtime_knowledge": 11,
    "test_sam_registration_fetch": 30,
    "test_sam_registration_recovery": 15,
    "test_sam_resume_runtime": 41,
    "test_sam_runtime_consent": 91,
    "test_sam_scope_sealed_preflight": 14,
    "test_scenario_council": 160,
    "test_scenario_evidence": 47,
    "test_scenario_import": 30,
    "test_scenario_store": 21,
    "test_scenario_workspace": 16,
    "test_simulated_receivables": 92,
    "test_thread_scout": 62,
    "test_windows_job_creation_native": 21,
    "test_windows_staged_child": 21,
    "test_windows_worker_binding": 23,
}


def preflight(root):
    for path in ("desktop.py", "resources/desktop/exchange.ico", "requirements-build-windows.txt"):
        source = root / path
        if not source.is_file() or source.is_symlink() or not source.stat().st_size:
            raise ValueError(f"Missing packaging input {path}")


def schedule(times, count):
    if type(count) is not int or not 1 <= count <= min(16, len(times)):
        raise ValueError("Invalid shard count or insufficient modules")
    if any(type(weight) is not int or weight <= 0 for weight in times.values()):
        raise ValueError("Expected positive integer weights")
    loads = [0] * count
    plan = {}
    for name in sorted(times, key=lambda name: (-times[name], name)):
        target = loads.index(min(loads))
        plan[name] = target
        loads[target] += times[name]
    return plan


def flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


def discover():
    loader = unittest.TestLoader()
    suite = loader.discover(str(ROOT / "tests"))
    if loader.errors:
        raise RuntimeError("\n".join(loader.errors))
    return list(flatten(suite))


def select(cases, index, count, *, use_split=False):
    if type(index) is not int or type(count) is not int or not 0 <= index < count:
        raise ValueError("Invalid shard index")
    # Some tests import other TestCase classes. Preserve every discovery
    # occurrence, including distinct instances with identical test IDs.
    if len(set(map(id, cases))) != len(cases):
        raise ValueError("Repeated TestCase instance")
    # Use the same committed table on every runner. Differences in platform
    # discovery must never shift another module between workers.
    plan = schedule(SLOW_MODULES, count)
    if use_split:
        from tools.parallel_checks import split_plan
        plan = split_plan(SLOW_MODULES, count, plan)
    selected = []
    for case in cases:
        name = type(case).__module__
        if name not in plan:
            plan[name] = int.from_bytes(sha256(name.encode()).digest()[:8], "big") % count
        if plan[name] == index:
            selected.append(case)
    if not selected:
        raise ValueError("No tests selected")
    return selected


class TimedResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.module_seconds = Counter()

    def startTest(self, test):
        self.started = time.monotonic()
        super().startTest(test)

    def stopTest(self, test):
        self.module_seconds[type(test).__module__] += time.monotonic() - self.started
        super().stopTest(test)


def execute(cases, stream):
    return unittest.TextTestRunner(
        stream=stream, verbosity=2, resultclass=TimedResult
    ).run(unittest.TestSuite(cases))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--use-pytest-split", action="store_true")
    parser.add_argument("--shard", type=int)
    parser.add_argument("--count", type=int)
    parser.add_argument("--focus", help="Local feedback only. Match a test ID substring.")
    args = parser.parse_args()
    if (args.shard is None) != (args.count is None):
        parser.error("Provide both --shard and --count")
    if args.focus is not None and (args.count is not None or not args.focus.strip()):
        parser.error("Focus requires a nonempty filter and cannot be used in CI shards")
    if args.use_pytest_split and (args.count is None or not 2 <= args.count <= 8):
        parser.error("Use pytest-split with 2 to 8 shards")
    preflight(ROOT)
    cases = discover()
    if args.focus:
        cases = [case for case in cases if args.focus in case.id()]
        print("Focused local check only", flush=True)
    selected = select(cases, args.shard if args.count is not None else 0,
                      args.count if args.count is not None else 1, use_split=args.use_pytest_split)
    print(f"Selected {len(selected)} of {len(cases)} discovered tests", flush=True)
    result = execute(selected, sys.stderr)
    for name, seconds in result.module_seconds.most_common(15):
        print(f"Module timing {name} {seconds:.2f}s")
    if not result.wasSuccessful() or result.testsRun == 0:
        print("Regression failed. Focus locally with python -m tools.dev_checks --focus TEST_NAME")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
