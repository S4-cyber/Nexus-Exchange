"""Review-only composition of the owned job and claimed recovery consent."""
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from nexus_exchange import sam_registration_recovery as recovery
from nexus_exchange.sam_recovery_consent import RecoveryConsent
from nexus_exchange.windows_worker_job import _Job

NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)
ATTEMPT = ('a' * 32, 'b' * 32, 'c' * 64)
STAMP = int(NOW.timestamp())


class _Ledger:
    def __init__(self, path):
        self.path = path
        self.rows = [(1, ATTEMPT[0], STAMP, None, None, *ATTEMPT[1:], STAMP)]
        self.writes = 0
        self.commits = 0

    @contextmanager
    def _authenticated_transaction(self):
        before = list(self.rows)
        try:
            yield self, b'k' * 32
        except Exception:
            self.rows = before
            raise
        else:
            if self.rows != before:
                self.commits += 1

    def _history(self, db):
        return list(self.rows)

    def execute(self, sql, args):
        if sql != 'UPDATE main.reservations SET completed=?,outcome=? WHERE seq=?':
            raise AssertionError('unexpected fixture write')
        self.writes += 1
        row = self.rows[0]
        if args[2] != row[0]:
            return SimpleNamespace(rowcount=0)
        self.rows[0] = (*row[:3], args[0], args[1], *row[5:])
        return SimpleNamespace(rowcount=1)


class OwnedWorkerRecoveryTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.budget = _Ledger(Path(tmp.name) / 'ledger')
        p = patch.object(recovery, 'SealedRegistrationBudget', _Ledger)
        p.start()
        self.addCleanup(p.stop)
        self.api = Mock()
        self.api.active.return_value = 1
        self.job = _Job(self.api, 10)
        self.job.adopt_created_member(20, contains=lambda *_: True)
        self.exited = Mock(return_value=True)
        self.revision = 1
        self.halted = True

    def bind(self, **changes):
        options = dict(job=self.job, process_handle=20, exited=self.exited,
                       claimed_attempt=ATTEMPT, clock=lambda: 100)
        options.update(changes)
        return RecoveryConsent.for_owned_job(self.budget, lambda: self.revision,
                                             lambda: self.halted, **options)

    def terminate(self):
        self.job.terminate()
        self.api.active.return_value = 0

    def test_exact_bound_job_and_terminal_commit(self):
        bridge = self.bind()
        self.terminate()
        report = bridge.prepare(NOW)
        result = bridge.consume(report['token'], NOW, confirmed=True)
        self.assertEqual(self.budget.commits, 1)
        self.assertEqual(self.budget.rows[0][3:5], (STAMP, 'INTERRUPTED'))
        self.assertEqual(result['outcome'], 'INTERRUPTED')
        self.assertIs(result['dispatch_enabled'], False)
        self.assertIs(result['containment_independently_verified'], False)
        self.assertEqual(self.exited.call_count, 8)
        self.assertTrue(all(c.args == (20,) for c in self.exited.call_args_list))
        for value in ATTEMPT:
            self.assertNotIn(value, repr(report) + repr(result))
        with self.assertRaises(PermissionError):
            bridge.consume(report['token'], NOW, confirmed=True)

    def test_job_cannot_be_rebound_to_another_claim(self):
        self.bind()
        for attempt in (ATTEMPT, ('d' * 32, *ATTEMPT[1:])):
            with self.assertRaises(PermissionError):
                self.bind(claimed_attempt=attempt)
        self.assertEqual(self.budget.writes, 0)

    def test_wrong_handle_and_missing_claim_denied(self):
        for changes in (dict(process_handle=21), dict(process_handle=True),
                        dict(claimed_attempt=None), dict(claimed_attempt=list(ATTEMPT)),
                        dict(exited=None)):
            with self.assertRaises(PermissionError):
                self.bind(**changes)
        self.bind()  # Invalid inputs did not bind a job.

    def test_cannot_bind_after_termination_or_legacy_admission(self):
        self.terminate()
        with self.assertRaises(PermissionError):
            self.bind()
        legacy = _Job(self.api, 30)
        legacy.assign_suspended(20)
        with self.assertRaises(PermissionError):
            self.bind(job=legacy)

    def test_wrong_claim_never_writes_even_with_valid_job(self):
        bridge = self.bind(claimed_attempt=('d' * 32, *ATTEMPT[1:]))
        self.terminate()
        with self.assertRaises(PermissionError):
            bridge.prepare(NOW)
        self.exited.assert_not_called()
        self.assertEqual(self.budget.writes, 0)

    def test_unterminated_closed_or_nonempty_job_denied(self):
        bridge = self.bind()
        for state in ('running', 'nonempty', 'closed'):
            if state == 'nonempty':
                self.terminate()
                self.api.active.return_value = 1
            elif state == 'closed':
                self.job.close()
            token = bridge.prepare(NOW)['token']
            with self.assertRaises(PermissionError):
                bridge.consume(token, NOW, confirmed=True)
        self.assertEqual(self.budget.writes, 0)

    def test_fresh_containment_loss_rolls_back_post_write(self):
        bridge = self.bind()
        self.terminate()
        self.exited.side_effect = [True] * 6 + [False]
        token = bridge.prepare(NOW)['token']
        with self.assertRaises(PermissionError):
            bridge.consume(token, NOW, confirmed=True)
        self.assertEqual(self.budget.writes, 1)
        self.assertEqual(self.budget.commits, 0)
        self.assertEqual(self.exited.call_count, 7)
        self.assertEqual(self.budget.rows[0][3:5], (None, None))

    def test_halt_revision_and_foreign_thread_denied(self):
        bridge = self.bind()
        self.terminate()
        token = bridge.prepare(NOW)['token']
        denied = []
        def foreign():
            try:
                bridge.consume(token, NOW, confirmed=True)
            except PermissionError:
                denied.append(True)
        thread = Thread(target=foreign)
        thread.start()
        thread.join()
        self.assertEqual(denied, [True])
        self.revision += 1
        with self.assertRaises(PermissionError):
            bridge.consume(token, NOW, confirmed=True)
        self.halted = False
        with self.assertRaises(PermissionError):
            bridge.prepare(NOW)
        self.exited.assert_not_called()
        self.assertEqual(self.budget.writes, 0)
