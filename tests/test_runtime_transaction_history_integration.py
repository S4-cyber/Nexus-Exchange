"""Exercise the real runtime lock and native protected history on hosted CI."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import os
from pathlib import Path
import tempfile
import unittest

from nexus_exchange.runtime_guard import RuntimeGuard
from test_usaspending_history import AWARD, NOW, page


class RuntimeTransactionHistoryIntegrationTests(unittest.TestCase):
    def test_real_runtime_empty_read_and_halt(self):
        with tempfile.TemporaryDirectory() as directory:
            with RuntimeGuard(directory, clock=lambda: NOW) as guard:
                with self.assertRaises(PermissionError):
                    guard.read_transaction_history(award_id=AWARD, confirmed=True)
                guard.resume()
                result = guard.read_transaction_history(award_id=AWARD, confirmed=True)
                self.assertEqual(result['transactions'], [])
                self.assertFalse(result['external_authority'])
                self.assertFalse((Path(directory) / 'scout-usaspending-history.dpapi').exists())
                with ThreadPoolExecutor(max_workers=1) as worker:
                    future = worker.submit(guard.read_transaction_history, award_id=AWARD, confirmed=True)
                    with self.assertRaises(PermissionError):
                        future.result(timeout=5)
                with self.assertRaises(PermissionError):
                    RuntimeGuard(directory, clock=lambda: NOW)
                guard.set()
                with self.assertRaises(PermissionError):
                    guard.record_transaction_history([page()], award_id=AWARD, retrieved_at=NOW, confirmed=True)
                self.assertFalse((Path(directory) / 'scout-usaspending-history.dpapi').exists())

    @unittest.skipUnless(os.name == 'nt', 'native current-user DPAPI requires Windows')
    def test_native_history_across_owned_sessions(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'scout-usaspending-history.dpapi'
            with RuntimeGuard(directory, clock=lambda: NOW) as guard:
                guard.resume()
                report = guard.record_transaction_history([page()], award_id=AWARD,
                                                          retrieved_at=NOW, confirmed=True)
                self.assertEqual(report['transactions'][0]['obligation_cents'], -100)
                sealed = path.read_bytes()
                self.assertNotIn(AWARD.encode(), sealed)
            later = NOW + timedelta(seconds=1)
            with RuntimeGuard(directory, clock=lambda: later) as guard:
                guard.resume()
                guard.record_transaction_history([page()], award_id=AWARD,
                                                 retrieved_at=NOW, confirmed=True)
                self.assertEqual(path.read_bytes(), sealed)
                report = guard.record_transaction_history([page(3)], award_id=AWARD,
                                                          retrieved_at=later, confirmed=True)
                self.assertEqual([x['obligation_cents'] for x in report['transactions']], [-100, 300])
                self.assertFalse(report['snapshot_verified'])
                self.assertFalse(report['execution_eligible'])

    def test_real_runtime_empty_retention_and_foreign_thread_denial(self):
        with tempfile.TemporaryDirectory() as directory:
            with RuntimeGuard(directory, clock=lambda: NOW) as guard:
                scope = dict(award_id=AWARD, before=NOW.isoformat(), confirmed=True)
                with self.assertRaises(PermissionError):
                    guard.preview_transaction_retention(**scope)
                guard.resume()
                plan = guard.preview_transaction_retention(**scope)
                self.assertEqual(plan['remove_count'], 0)
                apply = dict(scope, expected_plan_sha256=plan['plan_sha256'])
                with ThreadPoolExecutor(max_workers=1) as worker:
                    future = worker.submit(guard.apply_transaction_retention, **apply)
                    with self.assertRaises(PermissionError):
                        future.result(timeout=5)
                self.assertEqual(guard.apply_transaction_retention(**apply)['removed_count'], 0)
                self.assertFalse((Path(directory) / 'scout-usaspending-history.dpapi').exists())
                guard.set()
                with self.assertRaises(PermissionError):
                    guard.apply_transaction_retention(**apply)

    @unittest.skipUnless(os.name == 'nt', 'native current-user DPAPI requires Windows')
    def test_native_retention_stale_plan_and_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'scout-usaspending-history.dpapi'
            later = NOW + timedelta(seconds=1)
            last = NOW + timedelta(seconds=2)
            scope = dict(award_id=AWARD, before=last.isoformat(), confirmed=True)
            with RuntimeGuard(directory, clock=lambda: last) as guard:
                guard.resume()
                for amount, stamp in ((1, NOW), (2, later)):
                    guard.record_transaction_history([page(amount)], award_id=AWARD,
                                                     retrieved_at=stamp, confirmed=True)
                sealed = path.read_bytes()
                stale = guard.preview_transaction_retention(**scope)
                self.assertEqual(path.read_bytes(), sealed)
                guard.record_transaction_history([page(3)], award_id=AWARD,
                                                 retrieved_at=last, confirmed=True)
                sealed = path.read_bytes()
                with self.assertRaises(ValueError):
                    guard.apply_transaction_retention(**scope, expected_plan_sha256=stale['plan_sha256'])
                self.assertEqual(path.read_bytes(), sealed)
                plan = guard.preview_transaction_retention(**scope)
                self.assertEqual(plan['remove_count'], 2)
                report = guard.apply_transaction_retention(**scope, expected_plan_sha256=plan['plan_sha256'])
                self.assertEqual(report['removed_count'], 2)
                self.assertFalse(report['external_authority'])
                with self.assertRaises(ValueError):
                    guard.apply_transaction_retention(**scope, expected_plan_sha256=plan['plan_sha256'])
            with RuntimeGuard(directory, clock=lambda: last) as guard:
                guard.resume()
                result = guard.read_transaction_history(award_id=AWARD, confirmed=True)
                self.assertEqual(len(result['observations']), 1)
                self.assertEqual([x['obligation_cents'] for x in result['transactions']], [300])
                self.assertFalse(result['execution_eligible'])
