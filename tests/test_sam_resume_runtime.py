from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from nexus_exchange.runtime_guard import RuntimeGuard
from nexus_exchange.sam_registration_key import RegistrationKeyVault
from nexus_exchange.sam_registration_seal import SealedRegistrationBudget

NOW = datetime(2026, 12, 6, tzinfo=timezone.utc)
SCOPE = dict(task='a' * 32, binding='b' * 64)
PERMIT = dict(approved=True, quota_confirmed=True, halt_check=lambda: False)


class RuntimeSAMResumeTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.budget = SealedRegistrationBudget(self.root)
        crypt = patch('nexus_exchange.sam_registration_key._crypt',
                      side_effect=lambda data, encrypt: data[::-1])
        crypt.start()
        self.addCleanup(crypt.stop)

    def guard(self):
        return RuntimeGuard(self.root, clock=lambda: NOW)

    def test_absent_pair_does_not_provision_on_resume(self):
        with self.guard() as guard:
            guard.resume()
            self.assertFalse(guard.is_set())
            self.assertFalse(self.budget.path.exists())
            self.assertFalse(RegistrationKeyVault(self.root).path.exists())
            self.assertIs(guard.status()['external_authority'], False)

    def test_open_reservation_and_claim_hold_resume_across_restart(self):
        self.budget.initialize(approved=True)
        token = self.budget.reserve(NOW, **SCOPE, **PERMIT)
        for claim in (False, True):
            if claim:
                self.budget.claim(token, NOW, **SCOPE, **PERMIT)
            before = self.budget.path.read_bytes()
            with self.guard() as guard:
                revision = guard.status()['revision']
                with self.assertRaisesRegex(PermissionError, 'SAM accounting requires halted review'):
                    guard.resume()
                self.assertTrue(guard.is_set())
                self.assertEqual(guard.status()['revision'], revision)
                self.assertEqual(self.budget.path.read_bytes(), before)
        # Synthetic trusted completion, never a production recovery or retry.
        self.budget.finish(token, NOW, 'FAILED', **SCOPE)
        before = self.budget.path.read_bytes()
        with self.guard() as guard:
            guard.resume()
            self.assertFalse(guard.is_set())
            self.assertEqual(self.budget.path.read_bytes(), before)
            self.assertIs(guard.status()['external_authority'], False)

    def test_partial_pair_detected_on_idempotent_resume(self):
        with self.guard() as guard:
            guard.resume()
            key = RegistrationKeyVault(self.root).path
            key.write_bytes(b'owned fixture')
            with self.assertRaisesRegex(PermissionError, 'SAM accounting requires halted review'):
                guard.resume()
            self.assertTrue(guard.is_set())
            self.assertEqual(guard.status()['persisted_state'], 'halted')
            self.assertEqual(key.read_bytes(), b'owned fixture')
            self.assertFalse(self.budget.path.exists())

    def test_inspection_exception_is_redacted_and_halts_active_runtime(self):
        with self.guard() as guard:
            guard.resume()
            with patch.object(guard, 'sam_accounting_status', side_effect=RuntimeError('private diagnostic')):
                with self.assertRaisesRegex(PermissionError, '^SAM accounting requires halted review$'):
                    guard.resume()
            self.assertTrue(guard.is_set())
            self.assertEqual(guard.status()['persisted_state'], 'halted')

    def test_primary_state_fault_precedes_accounting_probe(self):
        with self.guard() as guard:
            guard.resume()
            db = guard.events.db
            db.execute("UPDATE main.runtime_guard_v1 SET state='halted',reason='emergency'")
            changes = db.total_changes
            with patch.object(guard, 'sam_accounting_status') as probe:
                with self.assertRaisesRegex(ValueError, 'runtime state disagrees'):
                    guard.resume()
                probe.assert_not_called()
            self.assertTrue(guard.is_set())
            self.assertTrue(guard._faulted)
            self.assertEqual(db.total_changes, changes)

    def test_marker_durability_fault_precedes_accounting_probe(self):
        with self.guard() as guard:
            db = guard.events.db
            previous = guard._read()
            db.execute("PRAGMA synchronous=OFF")
            try:
                with patch.object(guard, 'sam_accounting_status') as probe:
                    with self.assertRaisesRegex(PermissionError, 'durability'):
                        guard.resume()
                    probe.assert_not_called()
                self.assertTrue(guard.is_set())
                self.assertTrue(guard._faulted)
                self.assertEqual(guard._read(), previous)
                self.assertFalse(db.in_transaction)
            finally:
                db.execute("PRAGMA synchronous=FULL")
