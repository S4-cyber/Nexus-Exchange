"""Owned local history fixtures and the real RuntimeGuard; no provider requests."""
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from nexus_exchange.runtime_guard import RuntimeGuard
from nexus_exchange.usaspending_history_vault import TransactionHistory
from test_usaspending_history import AWARD, NOW, page


class HistoryRuntimeReservationTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name).resolve()

    def guard(self):
        return RuntimeGuard(self.directory, clock=lambda: NOW)

    def write(self, guard, *, retention=False):
        if retention:
            return guard.apply_transaction_retention(award_id=AWARD,
                before=NOW.isoformat(), expected_plan_sha256='a'*64, confirmed=True)
        return guard.record_transaction_history([page()], award_id=AWARD,
            retrieved_at=NOW, confirmed=True)

    def test_both_write_facades_exclude_nested_actions_and_expire_permits(self):
        with self.guard() as guard:
            guard.resume()
            prior = []
            def adapter(store, *args, **kwargs):
                store._permit()
                with self.assertRaises(PermissionError):
                    guard.resume()
                with self.assertRaises(PermissionError):
                    guard.read_transaction_history(award_id=AWARD, confirmed=True)
                for stale in prior:
                    with self.assertRaises(PermissionError):
                        stale()
                prior.append(store._permit)
                return {'fixture': True}
            for name in ('record', 'apply_retention'):
                with self.subTest(name=name), patch.object(TransactionHistory, name, adapter):
                    self.assertEqual(self.write(guard, retention=name == 'apply_retention'),
                                     {'fixture': True})
                with self.assertRaises(PermissionError):
                    prior[-1]()
                guard.resume()

    def test_uncertain_cleanup_and_unconfirmed_write_never_create_history(self):
        with self.guard() as guard:
            guard.resume()
            observed = guard.status()
            for cleanup in (None, True, 0):
                with self.subTest(cleanup=cleanup), patch.object(guard, 'status',
                        return_value=dict(observed, advisory_cleanup_unconfirmed=cleanup)):
                    for retention in (False, True):
                        with self.assertRaises(PermissionError):
                            self.write(guard, retention=retention)
                guard.resume()
            for confirmed in (None, False, 1):
                with self.assertRaises(PermissionError):
                    guard.record_transaction_history([page()], award_id=AWARD,
                        retrieved_at=NOW, confirmed=confirmed)
            self.assertFalse((self.directory/'scout-usaspending-history.dpapi').exists())

    def test_halt_during_adapter_withholds_result_and_allows_halted_close(self):
        with self.guard() as guard:
            guard.resume()
            def stop(store, *args, **kwargs):
                store._permit()
                guard.set()
                return {'fixture': True}
            with patch.object(TransactionHistory, 'record', stop):
                with self.assertRaises(PermissionError):
                    self.write(guard)
            self.assertTrue(guard.is_set())
            guard._require_idle()

    def test_real_history_write_retention_and_failure_cleanup(self):
        def crypt(raw, encrypt):
            # Reversible fixture encoding only; not native encryption.
            if encrypt:
                return b'fixture:' + raw
            self.assertTrue(raw.startswith(b'fixture:'))
            return raw[len(b'fixture:'):]
        with self.guard() as guard:
            guard.resume()
            with patch('nexus_exchange.account_vault._crypt', side_effect=OSError('fixture failure')):
                with self.assertRaises(OSError):
                    self.write(guard)
            guard.resume()
            with patch('nexus_exchange.account_vault._crypt', side_effect=crypt):
                self.write(guard)
                guard.record_transaction_history([page(3)], award_id=AWARD,
                    retrieved_at=NOW+timedelta(seconds=1), confirmed=True)
                before = (NOW+timedelta(days=1)).isoformat()
                plan = guard.preview_transaction_retention(award_id=AWARD,
                    before=before, confirmed=True)
                result = guard.apply_transaction_retention(award_id=AWARD, before=before,
                    expected_plan_sha256=plan['plan_sha256'], confirmed=True)
                self.assertEqual(result['removed_count'], 1)
                view = guard.read_transaction_history(award_id=AWARD, confirmed=True)
                self.assertEqual(len(view['observations']), 1)
                self.assertEqual(view['transactions'][0]['obligation_cents'], 300)
                self.assertFalse(view['external_authority'])
