"""Claim-bound recovery policy tests with a controlled ledger boundary."""
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from nexus_exchange import sam_registration_recovery as recovery
from nexus_exchange.sam_recovery_consent import RecoveryConsent

NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)
STAMP = int(NOW.timestamp())
ATTEMPT = ('a' * 32, 'b' * 32, 'c' * 64)


class _Ledger:
    def __init__(self, path):
        self.path = path
        self.db = Mock()
        self.db.execute.side_effect = self._execute
        self.rows = [(1, ATTEMPT[0], STAMP, None, None, *ATTEMPT[1:], STAMP)]

    @contextmanager
    def _authenticated_transaction(self):
        before = list(self.rows)
        try:
            yield self.db, b'k' * 32
        except Exception:
            self.rows = before
            raise

    def _history(self, db):
        return list(self.rows)

    def _execute(self, sql, args):
        if sql != 'UPDATE main.reservations SET completed=?,outcome=? WHERE seq=?':
            raise AssertionError('unexpected fixture write')
        row = self.rows[0]
        if args[2] != row[0]:
            return SimpleNamespace(rowcount=0)
        self.rows[0] = (*row[:3], args[0], args[1], *row[5:])
        return SimpleNamespace(rowcount=1)


class ClaimedRecoveryTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.budget = _Ledger(Path(tmp.name) / 'ledger')
        p = patch.object(recovery, 'SealedRegistrationBudget', _Ledger)
        p.start()
        self.addCleanup(p.stop)

    def preview(self, attempt=ATTEMPT):
        return recovery.preview_interruption(self.budget, NOW, halted_check=lambda: True,
                                             claimed_attempt=attempt)

    def recover(self, preview, attempt=ATTEMPT):
        return recovery.recover_interruption(self.budget, preview, NOW, approved=True,
                                             halted_check=lambda: True, containment_check=lambda: True,
                                             claimed_attempt=attempt)

    def test_exact_claim_and_no_identity_in_report(self):
        preview = self.preview()
        result = self.recover(preview)
        for value in ATTEMPT:
            self.assertNotIn(value, repr(preview) + repr(result))
        self.assertEqual(result['outcome'], 'INTERRUPTED')
        self.assertFalse(result['dispatch_enabled'])
        self.budget.db.execute.assert_called_once_with(
            'UPDATE main.reservations SET completed=?,outcome=? WHERE seq=?',
            (STAMP, 'INTERRUPTED', 1))
        self.assertEqual(self.budget.rows[0][3:5], (STAMP, 'INTERRUPTED'))

    def test_wrong_or_malformed_claim_denied(self):
        for i in range(3):
            other = list(ATTEMPT)
            other[i] = 'd' * len(other[i])
            with self.assertRaises(recovery.RecoveryDenied):
                self.preview(tuple(other))
            with self.assertRaises(recovery.RecoveryDenied):
                self.recover(self.preview(), tuple(other))
        for other in (list(ATTEMPT), ('x',), (True, *ATTEMPT[1:])):
            with self.assertRaises(recovery.RecoveryDenied):
                self.preview(other)
        self.budget.db.execute.assert_not_called()

    def test_unclaimed_row_denied(self):
        self.budget.rows[0] = self.budget.rows[0][:-1] + (None,)
        with self.assertRaises(recovery.RecoveryDenied):
            self.preview()
        self.budget.db.execute.assert_not_called()

    def test_cannot_downgrade_or_upgrade_preview_mode(self):
        bound, unbound = self.preview(), self.preview(None)
        self.assertNotEqual(bound['pin'], unbound['pin'])
        with self.assertRaises(recovery.RecoveryDenied):
            self.recover(bound, None)
        with self.assertRaises(recovery.RecoveryDenied):
            self.recover(unbound)
        self.budget.db.execute.assert_not_called()

    def test_new_claim_invalidates_old_preview(self):
        preview = self.preview()
        row = self.budget.rows[0]
        self.budget.rows[0] = (row[0], 'd' * 32, *row[2:])
        with self.assertRaises(recovery.RecoveryDenied):
            self.recover(preview)
        self.budget.db.execute.assert_not_called()

    def test_consent_passes_exact_claim_to_containment(self):
        contained = Mock(return_value=True)
        bridge = RecoveryConsent(self.budget, lambda: 1, lambda: True, contained,
                                 clock=lambda: 100, claimed_attempt=ATTEMPT)
        report = bridge.prepare(NOW)
        self.assertEqual(bridge.consume(report['token'], NOW, confirmed=True)['outcome'], 'INTERRUPTED')
        self.assertEqual(self.budget.rows[0][3:5], (STAMP, 'INTERRUPTED'))
        self.assertGreaterEqual(contained.call_count, 3)
        self.assertTrue(all(call.args == (ATTEMPT,) for call in contained.call_args_list))
        with self.assertRaises(PermissionError):
            bridge.consume(report['token'], NOW, confirmed=True)

    def test_consent_wrong_claim_never_reaches_containment(self):
        contained = Mock(return_value=True)
        bridge = RecoveryConsent(self.budget, lambda: 1, lambda: True, contained,
                                 clock=lambda: 100, claimed_attempt=('d' * 32, *ATTEMPT[1:]))
        with self.assertRaises(PermissionError):
            bridge.prepare(NOW)
        contained.assert_not_called()
        self.budget.db.execute.assert_not_called()
