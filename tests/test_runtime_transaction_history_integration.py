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
