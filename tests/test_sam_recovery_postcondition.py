"""Fault-injection coverage of exact recovery mutation and transaction rollback.

The synthetic SQLite adapter deliberately bypasses the sealed ledger's schema
admission to inject write faults. It does not represent an admitted production
schema, DPAPI protection or independently verified worker containment.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from nexus_exchange import sam_registration_recovery as recovery

NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)
STAMP = int(NOW.timestamp())


class _FaultLedger:
    def __init__(self, root):
        self.path = root / 'owned-fixture.db'
        self.db = sqlite3.connect(':memory:')
        self.db.execute('CREATE TABLE reservations (seq INTEGER PRIMARY KEY, token TEXT, '
                        'reserved INTEGER, completed INTEGER, outcome TEXT, task TEXT, '
                        'binding TEXT, claimed INTEGER)')
        with self.db:
            self.db.executemany('INSERT INTO reservations VALUES (?,?,?,?,?,?,?,?)', [
                (1, '1'*32, STAMP-120, STAMP-90, 'FAILED', 'a'*32, 'b'*64, STAMP-120),
                (2, '2'*32, STAMP-5, None, None, 'c'*32, 'd'*64, STAMP-5),
            ])

    @staticmethod
    def _history(db):
        return db.execute('SELECT * FROM reservations ORDER BY seq').fetchall()

    @contextmanager
    def _authenticated_transaction(self):
        with self.db:
            yield self.db, b'k'*32


class RecoveryPostconditionTests(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.budget = _FaultLedger(Path(root.name))
        self.addCleanup(self.budget.db.close)
        context = patch.object(recovery, 'SealedRegistrationBudget', _FaultLedger)
        context.start()
        self.addCleanup(context.stop)

    def rows(self):
        return self.budget._history(self.budget.db)

    def finish(self):
        preview = recovery.preview_interruption(self.budget, NOW, halted_check=lambda: True)
        return recovery.recover_interruption(self.budget, preview, NOW, approved=True,
                                             halted_check=lambda: True, containment_check=lambda: True)

    def test_exact_terminal_transition(self):
        before = self.rows()
        result = self.finish()
        self.assertEqual(self.rows(), before[:-1] + [before[-1][:3] + (STAMP, 'INTERRUPTED') + before[-1][5:]])
        self.assertEqual(result['outcome'], 'INTERRUPTED')
        self.assertIs(result['external_authority'], False)
        self.assertIs(result['dispatch_enabled'], False)

    def test_silently_ignored_write_cannot_report_success(self):
        self.budget.db.execute('CREATE TRIGGER ignore_close BEFORE UPDATE ON reservations '
                               'BEGIN SELECT RAISE(IGNORE); END')
        before = self.rows()
        with self.assertRaisesRegex(recovery.RecoveryDenied, '^SAM_RECOVERY_WRITE_MISMATCH$'):
            self.finish()
        self.assertEqual(self.rows(), before)

    def test_wrong_outcome_rolls_back(self):
        self.budget.db.execute("CREATE TRIGGER wrong_outcome AFTER UPDATE ON reservations "
                               "WHEN NEW.outcome='INTERRUPTED' BEGIN UPDATE reservations "
                               "SET outcome='FAILED' WHERE seq=NEW.seq; END")
        before = self.rows()
        with self.assertRaisesRegex(recovery.RecoveryDenied, '^SAM_RECOVERY_WRITE_MISMATCH$'):
            self.finish()
        self.assertEqual(self.rows(), before)

    def test_collateral_history_change_rolls_back(self):
        self.budget.db.execute("CREATE TRIGGER collateral AFTER UPDATE ON reservations "
                               "WHEN NEW.seq=2 BEGIN UPDATE reservations SET binding='" + 'e'*64 +
                               "' WHERE seq=1; END")
        before = self.rows()
        with self.assertRaisesRegex(recovery.RecoveryDenied, '^SAM_RECOVERY_WRITE_MISMATCH$'):
            self.finish()
        self.assertEqual(self.rows(), before)
