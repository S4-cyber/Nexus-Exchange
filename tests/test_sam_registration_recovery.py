from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from nexus_exchange.sam_registration_key import RegistrationKeyVault
from nexus_exchange.sam_registration_seal import SealedRegistrationBudget
from nexus_exchange.sam_registration_recovery import (
    RecoveryDenied, preview_interruption, recover_interruption,
)

NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)
SCOPE = dict(task='a' * 32, binding='b' * 64)
PERMIT = dict(approved=True, quota_confirmed=True, halt_check=lambda: False)
RECOVERY = dict(approved=True, halted_check=lambda: True, containment_check=lambda: True)


class InterruptedRegistrationTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.budget = SealedRegistrationBudget(self.root)
        vault = RegistrationKeyVault(self.root)
        for name, options in [('initialize', dict(side_effect=lambda **kw: vault.path.touch(exist_ok=False))),
                              ('load', dict(return_value=b'k' * 32))]:
            mock = patch.object(RegistrationKeyVault, name, **options)
            mock.start()
            self.addCleanup(mock.stop)
        self.budget.initialize(approved=True)

    def reserve(self, claimed=True):
        token = self.budget.reserve(NOW, **SCOPE, **PERMIT)
        if claimed:
            self.budget.claim(token, NOW, **SCOPE, **PERMIT)
        return token

    def preview(self, now=NOW):
        return preview_interruption(self.budget, now, halted_check=lambda: True)

    def recover(self, preview, now=NOW, **changes):
        return recover_interruption(self.budget, preview, now, **dict(RECOVERY, **changes))

    def test_claimed_recovery_retains_capacity_and_terminal_task(self):
        token = self.reserve()
        self.budget = SealedRegistrationBudget(self.root)
        before = self.budget.path.read_bytes()
        preview = self.preview()
        self.assertEqual(self.budget.path.read_bytes(), before)
        self.assertEqual(preview['open_state'], 'CLAIMED')
        self.assertNotIn(token, repr(preview))
        self.assertNotIn(SCOPE['binding'], repr(preview))
        report = self.recover(preview)
        self.assertEqual(report['outcome'], 'INTERRUPTED')
        self.assertIs(report['external_authority'], False)
        self.assertIs(report['dispatch_enabled'], False)
        self.assertIs(report['containment_independently_verified'], False)
        self.budget = SealedRegistrationBudget(self.root)
        snapshot = self.budget.inspect(NOW)
        self.assertEqual(snapshot['reservation_count'], 1)
        self.assertEqual(snapshot['open_state'], 'NONE')
        with self.assertRaises(PermissionError):
            self.budget.reserve(NOW + timedelta(days=2), **SCOPE, **PERMIT)
        with self.assertRaises(RecoveryDenied):
            self.recover(preview)

    def test_unclaimed_recovery_requires_same_containment_gate(self):
        self.reserve(claimed=False)
        preview = self.preview()
        self.assertEqual(preview['open_state'], 'RESERVED')
        with self.assertRaises(RecoveryDenied):
            self.recover(preview, containment_check=lambda: False)
        self.assertEqual(self.budget.inspect(NOW)['open_state'], 'RESERVED')
        self.recover(preview)
        self.assertEqual(self.budget.inspect(NOW)['reservation_count'], 1)

    def test_denials_leave_exact_bytes_unchanged(self):
        self.reserve()
        preview = self.preview()
        before = self.budget.path.read_bytes()
        for changes in [dict(approved=1), dict(halted_check=lambda: False),
                        dict(containment_check=lambda: 1), dict(containment_check=lambda: None)]:
            with self.assertRaises(RecoveryDenied):
                self.recover(preview, **changes)
        with self.assertRaises(RecoveryDenied):
            self.recover(preview, NOW + timedelta(seconds=30))
        with self.assertRaises(RecoveryDenied):
            self.recover(preview, NOW - timedelta(seconds=1))
        self.assertEqual(before, self.budget.path.read_bytes())

    def test_stale_preview_after_claim_and_completed_attempt(self):
        token = self.reserve(claimed=False)
        preview = self.preview()
        self.budget.claim(token, NOW, **SCOPE, **PERMIT)
        with self.assertRaises(RecoveryDenied):
            self.recover(preview)
        preview = self.preview()
        self.budget.finish(token, NOW, 'FAILED', **SCOPE)
        later = NOW + timedelta(seconds=60)
        self.budget.reserve(later, **SCOPE, **PERMIT)
        before = self.budget.path.read_bytes()
        with self.assertRaises(RecoveryDenied):
            self.recover(preview, later)
        self.assertEqual(before, self.budget.path.read_bytes())

    def test_containment_loss_after_write_rolls_back(self):
        self.reserve()
        preview = self.preview()
        before = self.budget.path.read_bytes()
        states = iter([True, True, False])
        with self.assertRaises(RecoveryDenied):
            self.recover(preview, containment_check=lambda: next(states))
        self.assertEqual(before, self.budget.path.read_bytes())
        self.assertEqual(self.budget.inspect(NOW)['open_state'], 'CLAIMED')

    def test_modified_preview_and_sidecar_denied(self):
        self.reserve()
        preview = self.preview()
        before = self.budget.path.read_bytes()
        for modified in [dict(preview, pin='0' * 64), dict(preview, open_state='RESERVED'),
                         dict(preview, as_of_utc_seconds=preview['as_of_utc_seconds'] - 1),
                         dict(preview, dispatch_enabled=True)]:
            with self.assertRaises(RecoveryDenied):
                self.recover(modified)
        self.assertEqual(before, self.budget.path.read_bytes())
        sidecar = self.budget.path.with_name(self.budget.path.name + '-journal')
        sidecar.write_bytes(b'fixture')
        with self.assertRaises(RecoveryDenied):
            self.preview()
        with self.assertRaises(RecoveryDenied):
            self.recover(preview)
        self.assertEqual(sidecar.read_bytes(), b'fixture')

    def test_tampered_ledger_denied_and_no_provisioning(self):
        import sqlite3
        from contextlib import closing
        with self.assertRaises(RecoveryDenied):
            self.preview()
        self.reserve()
        preview = self.preview()
        with closing(sqlite3.connect(self.budget.path)) as db, db:
            db.execute('UPDATE reservations SET binding=?', ('c' * 64,))
        before = self.budget.path.read_bytes()
        with self.assertRaises(RecoveryDenied):
            self.preview()
        with self.assertRaises(RecoveryDenied):
            self.recover(preview)
        self.assertEqual(before, self.budget.path.read_bytes())
        missing = self.root / 'missing'
        with self.assertRaises(RecoveryDenied):
            preview_interruption(SealedRegistrationBudget(missing), NOW, halted_check=lambda: True)
        self.assertFalse(missing.exists())

    def test_only_one_concurrent_recovery_commits(self):
        from concurrent.futures import ThreadPoolExecutor
        self.reserve()
        preview = self.preview()
        def attempt():
            try:
                recover_interruption(SealedRegistrationBudget(self.root), preview, NOW, **RECOVERY)
                return True
            except RecoveryDenied:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: attempt(), range(2)))
        self.assertEqual(sorted(outcomes), [False, True])
        snapshot = self.budget.inspect(NOW)
        self.assertEqual(snapshot['reservation_count'], 1)
        self.assertEqual(snapshot['open_state'], 'NONE')

    def test_halt_loss_and_callback_error_leave_attempt_open(self):
        self.reserve()
        preview = self.preview()
        before = self.budget.path.read_bytes()
        states = iter([True, True, False])
        with self.assertRaises(RecoveryDenied):
            self.recover(preview, halted_check=lambda: next(states))
        def broken():
            raise RuntimeError('private diagnostic')
        with self.assertRaisesRegex(RecoveryDenied, '^SAM_RECOVERY_UNAVAILABLE$'):
            self.recover(preview, containment_check=broken)
        self.assertEqual(before, self.budget.path.read_bytes())

    def test_owner_consent_recovers_exact_authenticated_attempt(self):
        from nexus_exchange.sam_recovery_consent import RecoveryConsent
        self.reserve()
        bridge = RecoveryConsent(self.budget, lambda: 1, lambda: True,
                                 lambda: True, clock=lambda: 100)
        report = bridge.prepare(NOW)
        self.assertNotIn('pin', report)
        result = bridge.consume(report['token'], NOW, confirmed=True)
        self.assertEqual(result['outcome'], 'INTERRUPTED')
        self.assertFalse(result['dispatch_enabled'])
        self.assertEqual(self.budget.inspect(NOW)['reservation_count'], 1)
        self.assertEqual(self.budget.inspect(NOW)['open_state'], 'NONE')
        with self.assertRaises(PermissionError):
            bridge.consume(report['token'], NOW, confirmed=True)

    def test_owner_consent_expiry_after_write_rolls_back(self):
        from nexus_exchange.sam_recovery_consent import RecoveryConsent
        self.reserve()
        tick = [100]
        calls = [0]
        def containment():
            calls[0] += 1
            if calls[0] == 4:
                tick[0] += 30_000_000_000
            return True
        bridge = RecoveryConsent(self.budget, lambda: 1, lambda: True,
                                 containment, clock=lambda: tick[0])
        token = bridge.prepare(NOW)['token']
        before = self.budget.path.read_bytes()
        with self.assertRaises(PermissionError):
            bridge.consume(token, NOW, confirmed=True)
        self.assertEqual(calls[0], 4)
        self.assertEqual(before, self.budget.path.read_bytes())
        self.assertEqual(self.budget.inspect(NOW)['open_state'], 'CLAIMED')
        with self.assertRaises(PermissionError):
            bridge.consume(token, NOW, confirmed=True)


    def test_claim_bound_owner_consent_and_mode_separation(self):
        from nexus_exchange.sam_recovery_consent import RecoveryConsent
        token = self.reserve()
        attempt = (token, SCOPE['task'], SCOPE['binding'])
        preview = preview_interruption(self.budget, NOW, halted_check=lambda: True,
                                       claimed_attempt=attempt)
        before = self.budget.path.read_bytes()
        with self.assertRaises(RecoveryDenied):
            self.recover(preview)
        with self.assertRaises(RecoveryDenied):
            self.recover(self.preview(), claimed_attempt=attempt)
        self.assertEqual(before, self.budget.path.read_bytes())
        observations = []
        def containment(receipt):
            observations.append(receipt)
            return receipt == attempt
        bridge = RecoveryConsent(self.budget, lambda: 1, lambda: True, containment,
                                 clock=lambda: 100, claimed_attempt=attempt)
        report = bridge.prepare(NOW)
        for value in attempt:
            self.assertNotIn(value, repr(report))
        self.assertEqual(bridge.consume(report['token'], NOW, confirmed=True)['outcome'], 'INTERRUPTED')
        self.assertGreaterEqual(len(observations), 3)
        self.assertTrue(all(value == attempt for value in observations))
        self.assertEqual(self.budget.inspect(NOW)['reservation_count'], 1)
        self.assertEqual(self.budget.inspect(NOW)['open_state'], 'NONE')

    def test_claim_bound_recovery_rolls_back_if_containment_lost(self):
        from nexus_exchange.sam_recovery_consent import RecoveryConsent
        token = self.reserve()
        attempt = (token, SCOPE['task'], SCOPE['binding'])
        observations = []
        def containment(receipt):
            observations.append(receipt)
            return receipt == attempt and len(observations) < 4
        bridge = RecoveryConsent(self.budget, lambda: 1, lambda: True, containment,
                                 clock=lambda: 100, claimed_attempt=attempt)
        report = bridge.prepare(NOW)
        before = self.budget.path.read_bytes()
        with self.assertRaises(PermissionError):
            bridge.consume(report['token'], NOW, confirmed=True)
        self.assertEqual(observations, [attempt] * 4)
        self.assertEqual(before, self.budget.path.read_bytes())
        self.assertEqual(self.budget.inspect(NOW)['open_state'], 'CLAIMED')

    def test_owned_job_recovery_commits_authenticated_sqlite(self):
        from unittest.mock import Mock
        from nexus_exchange.sam_recovery_consent import RecoveryConsent
        from nexus_exchange.windows_worker_job import _Job
        token = self.reserve()
        api = Mock()
        api.active.return_value = 1
        job = _Job(api, 10)
        job.adopt_created_member(20, contains=lambda *_: True)
        exited = Mock(return_value=True)
        bridge = RecoveryConsent.for_owned_job(
            self.budget, lambda: 1, lambda: True, job=job, process_handle=20,
            exited=exited, claimed_attempt=(token, SCOPE['task'], SCOPE['binding']),
            clock=lambda: 100)
        job.terminate()
        api.active.return_value = 0
        report = bridge.prepare(NOW)
        result = bridge.consume(report['token'], NOW, confirmed=True)
        self.assertEqual(result['outcome'], 'INTERRUPTED')
        self.assertIs(result['dispatch_enabled'], False)
        self.assertEqual(exited.call_count, 8)
        self.budget = SealedRegistrationBudget(self.root)
        snapshot = self.budget.inspect(NOW)
        self.assertEqual(snapshot['reservation_count'], 1)
        self.assertEqual(snapshot['open_state'], 'NONE')

    def test_owned_job_recovery_rolls_back_authenticated_sqlite(self):
        from unittest.mock import Mock
        from nexus_exchange.sam_recovery_consent import RecoveryConsent
        from nexus_exchange.windows_worker_job import _Job
        token = self.reserve()
        api = Mock()
        api.active.return_value = 1
        job = _Job(api, 10)
        job.adopt_created_member(20, contains=lambda *_: True)
        exited = Mock(side_effect=[True] * 6 + [False])
        bridge = RecoveryConsent.for_owned_job(
            self.budget, lambda: 1, lambda: True, job=job, process_handle=20,
            exited=exited, claimed_attempt=(token, SCOPE['task'], SCOPE['binding']),
            clock=lambda: 100)
        job.terminate()
        api.active.return_value = 0
        report = bridge.prepare(NOW)
        before = self.budget.path.read_bytes()
        with self.assertRaises(PermissionError):
            bridge.consume(report['token'], NOW, confirmed=True)
        self.assertEqual(exited.call_count, 7)
        self.assertEqual(before, self.budget.path.read_bytes())
        self.assertEqual(self.budget.inspect(NOW)['open_state'], 'CLAIMED')
        with self.assertRaises(PermissionError):
            bridge.consume(report['token'], NOW, confirmed=True)
