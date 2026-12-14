from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from nexus_exchange.runtime_guard import RuntimeGuard

NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)
TASK = 'a' * 32
BINDING = 'b' * 64


class RuntimeConsentTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.guard = RuntimeGuard(self.root, clock=lambda: NOW)
        self.addCleanup(self.guard.close)

    def prepare(self):
        return self.guard.prepare_sam_registration_consent(TASK, BINDING)

    def consume(self, token, **changes):
        args = dict(task=TASK, binding=BINDING, confirmed=True)
        args.update(changes)
        return self.guard.consume_sam_registration_consent(token, **args)

    def test_halted_then_one_use_without_accounting_creation(self):
        with self.assertRaises(PermissionError):
            self.prepare()
        self.guard.resume()
        token = self.prepare()
        self.assertEqual(self.consume(token), dict(consent_matched=True,
                         external_authority=False, dispatch_enabled=False))
        with self.assertRaises(PermissionError):
            self.consume(token)
        self.assertFalse((self.root / 'sam-registration-budget.sqlite3').exists())

    def test_halt_resume_and_other_owner_operation_invalidate(self):
        self.guard.resume()
        token = self.prepare()
        self.guard.set()
        self.guard.resume()
        with self.assertRaises(PermissionError):
            self.consume(token)
        token = self.prepare()
        self.guard.sam_accounting_status()
        with self.assertRaises(PermissionError):
            self.consume(token)

    def test_busy_or_pending_burns_preview(self):
        self.guard.resume()
        token = self.prepare()
        self.guard._operator_active = True
        try:
            with self.assertRaises(PermissionError):
                self.consume(token)
        finally:
            self.guard._operator_active = False
        with self.assertRaises(PermissionError):
            self.consume(token)
        for method in ('_council_pending', '_advisory_pending', '_live_advisory_marker_pending'):
            token = self.prepare()
            with patch.object(self.guard, method, return_value=1):
                with self.assertRaises(PermissionError):
                    self.consume(token)
            with self.assertRaises(PermissionError):
                self.consume(token)

    def test_foreign_thread_does_not_burn_preview(self):
        self.guard.resume()
        token = self.prepare()
        with ThreadPoolExecutor(max_workers=1) as pool:
            with self.assertRaises(PermissionError):
                pool.submit(self.consume, token).result()
        self.assertTrue(self.consume(token)['consent_matched'])

    def test_revision_and_confirmation_mismatch(self):
        self.guard.resume()
        token = self.prepare()
        state = self.guard._read()
        with patch.object(self.guard, '_read') as read:
            read.return_value = dict(state, revision=state['revision'] + 1)
            with self.assertRaises(PermissionError):
                self.consume(token)
        token = self.prepare()
        with self.assertRaises(PermissionError):
            self.consume(token, confirmed=1)
        with self.assertRaises(PermissionError):
            self.consume(token)


    def test_pending_probe_revision_drift_rejects_sample(self):
        self.guard.resume()
        def drift():
            self.guard.events.db.execute(
                "UPDATE main.runtime_guard_v1 SET revision=revision+1")
            return 0
        with patch.object(self.guard, '_advisory_pending', side_effect=drift):
            with self.assertRaises(PermissionError):
                self.guard._sam_consent_revision()
        self.assertEqual(self.guard._sam_consent_revision(), self.guard.status()['revision'])

    def test_pending_probe_marker_drift_rejects_sample(self):
        self.guard.resume()
        marker = False
        def drift():
            nonlocal marker
            marker = True
            return 0
        with patch.object(self.guard, '_live_advisory_marker_pending', side_effect=lambda: marker), \
                patch.object(self.guard, '_advisory_pending', side_effect=drift):
            with self.assertRaises(PermissionError):
                self.guard._sam_consent_revision()

    def test_pending_probe_worker_drift_rejects_sample(self):
        self.guard.resume()
        def drift():
            self.guard._operator_active = True
            return 0
        try:
            with patch.object(self.guard, '_advisory_pending', side_effect=drift):
                with self.assertRaises(PermissionError):
                    self.guard._sam_consent_revision()
        finally:
            self.guard._operator_active = False

    def test_pending_probe_fault_drift_rejects_sample(self):
        self.guard.resume()
        def drift():
            self.guard._faulted = True
            return 0
        with patch.object(self.guard, '_advisory_pending', side_effect=drift):
            with self.assertRaises(PermissionError):
                self.guard._sam_consent_revision()
