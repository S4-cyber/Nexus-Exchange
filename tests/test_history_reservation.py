"""Owner-local award-history reservation boundaries; no provider or crypto calls."""
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from nexus_exchange.runtime_guard import RuntimeGuard

NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)
AWARD = 'CONT_AWD_SYNTHETIC'
BEFORE = NOW.isoformat()


class HistoryReservationTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def guard(self):
        return RuntimeGuard(self.root, clock=lambda: NOW)

    def cases(self, guard):
        return (
            ('read', lambda confirmed: guard.read_transaction_history(award_id=AWARD, confirmed=confirmed)),
            ('record', lambda confirmed: guard.record_transaction_history([], award_id=AWARD, retrieved_at=NOW, confirmed=confirmed)),
            ('preview_retention', lambda confirmed: guard.preview_transaction_retention(award_id=AWARD, before=BEFORE, confirmed=confirmed)),
            ('apply_retention', lambda confirmed: guard.apply_transaction_retention(award_id=AWARD, before=BEFORE, expected_plan_sha256='0'*64, confirmed=confirmed)),
            ('context', lambda confirmed: guard.inspect_award_revision_context('0'*64, award_id=AWARD, confirmed=confirmed)),
        )

    def test_unconfirmed_and_ambiguous_cleanup_never_open_adapter(self):
        with self.guard() as guard:
            guard.resume()
            with (patch('nexus_exchange.usaspending_history_vault.TransactionHistory') as vault,
                  patch('nexus_exchange.runtime_guard.ScenarioCouncil') as council):
                with patch.object(guard, 'status') as status:
                    for _, invoke in self.cases(guard):
                        with self.assertRaises(PermissionError):
                            invoke(1)
                    status.assert_not_called()
                for cleanup in (None, 0, True):
                    with patch.object(guard, 'status', return_value=dict(state='offline_ready', advisory_cleanup_unconfirmed=cleanup)):
                        for name, invoke in self.cases(guard):
                            with self.subTest(cleanup=cleanup, operation=name), self.assertRaises(PermissionError):
                                invoke(True)
                vault.assert_not_called()
                council.assert_not_called()
                self.assertFalse(guard._operator_active)

    def test_scope_excludes_reentry_and_releases_on_adapter_exception(self):
        with self.guard() as guard:
            guard.resume()
            def reject(*args, **kwargs):
                self.assertTrue(guard._operator_active)
                with self.assertRaises(PermissionError):
                    guard.resume()
                with self.assertRaises(PermissionError):
                    guard.read_transaction_history(award_id=AWARD, confirmed=True)
                raise RuntimeError('synthetic adapter failure')
            with (patch('nexus_exchange.usaspending_history_vault.TransactionHistory') as vault,
                  patch('nexus_exchange.runtime_guard.ScenarioCouncil'),
                  patch('nexus_exchange.award_revision_context.build_award_revision_context', side_effect=reject)):
                for name, invoke in self.cases(guard):
                    if name != 'context':
                        getattr(vault.return_value, name).side_effect = reject
                    with self.subTest(operation=name), self.assertRaisesRegex(RuntimeError, 'synthetic adapter failure'):
                        invoke(True)
                    self.assertFalse(guard._operator_active)
                    self.assertFalse(guard.is_set())

    def test_stale_permit_cannot_be_reused(self):
        with self.guard() as guard:
            guard.resume()
            with patch('nexus_exchange.usaspending_history_vault.TransactionHistory') as vault:
                guard.read_transaction_history(award_id=AWARD, confirmed=True)
                old_permit = vault.call_args.kwargs['permit']
                with self.assertRaises(PermissionError):
                    old_permit()
                def read(**kwargs):
                    with self.assertRaises(PermissionError):
                        old_permit()
                    vault.call_args.kwargs['permit']()
                    return 'fixture'
                vault.return_value.read.side_effect = read
                self.assertEqual(guard.read_transaction_history(award_id=AWARD, confirmed=True), 'fixture')
                self.assertFalse(guard._operator_active)

    def test_halt_during_admission_prevents_adapter_entry(self):
        with self.guard() as guard:
            guard.resume()
            observed = guard.status()
            def halt():
                try:
                    guard.set()
                except PermissionError:
                    pass
            def status():
                worker = Thread(target=halt, daemon=True)
                worker.start()
                worker.join(2)
                self.assertFalse(worker.is_alive(), 'halt signal blocked during status read')
                return observed
            with (patch.object(guard, 'status', side_effect=status),
                  patch('nexus_exchange.usaspending_history_vault.TransactionHistory') as vault):
                with self.assertRaises(PermissionError):
                    guard.read_transaction_history(award_id=AWARD, confirmed=True)
                vault.assert_not_called()
            self.assertFalse(guard._operator_active)
            self.assertTrue(guard.is_set())

    def test_pending_recovery_denies_entry_and_releases_slot(self):
        with self.guard() as guard:
            guard.resume()
            with (patch.object(guard, '_council_pending', return_value=1),
                  patch('nexus_exchange.usaspending_history_vault.TransactionHistory') as vault):
                with self.assertRaises(PermissionError):
                    guard.read_transaction_history(award_id=AWARD, confirmed=True)
                vault.assert_not_called()
            self.assertFalse(guard._operator_active)

    def test_late_halt_withholds_result_and_releases_slot(self):
        with self.guard() as guard:
            guard.resume()
            def read(**kwargs):
                guard.set()
                return 'fixture'
            with patch('nexus_exchange.usaspending_history_vault.TransactionHistory') as vault:
                vault.return_value.read.side_effect = read
                with self.assertRaises(PermissionError):
                    guard.read_transaction_history(award_id=AWARD, confirmed=True)
            self.assertTrue(guard.is_set())
            self.assertFalse(guard._operator_active)


    def test_generation_drift_withholds_result(self):
        with self.guard() as guard:
            guard.resume()
            def read(**kwargs):
                # Fault injection: even without an asserted halt signal, the
                # admitted generation must remain unchanged until return.
                with guard._halt_lock:
                    guard._halt_generation += 1
                return 'fixture'
            with patch('nexus_exchange.usaspending_history_vault.TransactionHistory') as vault:
                vault.return_value.read.side_effect = read
                with self.assertRaises(PermissionError):
                    guard.read_transaction_history(award_id=AWARD, confirmed=True)
            self.assertFalse(guard._operator_active)
