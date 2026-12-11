from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from nexus_exchange.runtime_guard import RuntimeGuard
from nexus_exchange.sam_registration_key import RegistrationKeyVault
from nexus_exchange.sam_registration_scope import canonical_registration_scope
from nexus_exchange.sam_registration_seal import SealedRegistrationBudget

NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)
SECRET = b'k' * 32
UEI = 'ZZZZ12345678'
KEY = 'synthetic-key-123'
SCOPE = canonical_registration_scope(SECRET, UEI, KEY)
PERMIT = dict(approved=True, quota_confirmed=True, halt_check=lambda: False)


class SealedScopePreflightTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.budget = SealedRegistrationBudget(self.root)
        vault = RegistrationKeyVault(self.root)
        initializer = patch.object(RegistrationKeyVault, 'initialize',
                                   side_effect=lambda **kw: vault.path.touch(exist_ok=False))
        initializer.start()
        self.addCleanup(initializer.stop)
        loader = patch.object(RegistrationKeyVault, 'load', return_value=SECRET)
        self.load = loader.start()
        self.addCleanup(loader.stop)

    def test_missing_ledger_never_provisions(self):
        with self.assertRaises(FileNotFoundError):
            self.budget.preview_scope(UEI, KEY)
        self.assertFalse(self.budget.path.exists())

    def test_authenticated_scope_uses_one_key_and_no_mutation(self):
        self.budget.initialize(approved=True)
        before = self.budget.path.read_bytes()
        self.load.reset_mock()
        self.assertEqual(self.budget.preview_scope(UEI, KEY), SCOPE)
        self.assertEqual(self.load.call_count, 1)
        self.assertEqual(self.budget.path.read_bytes(), before)
        token = self.budget.reserve(NOW, **SCOPE, **PERMIT)
        with self.assertRaisesRegex(PermissionError, 'SAM_SCOPE_TASK_BLOCKED'):
            self.budget.preview_scope(UEI, KEY)
        self.budget.finish(token, NOW, 'FAILED', **SCOPE)
        before = self.budget.path.read_bytes()
        self.assertEqual(self.budget.preview_scope(UEI, KEY), SCOPE)
        with self.assertRaisesRegex(PermissionError, 'SAM_SCOPE_HISTORY_REVIEW_REQUIRED'):
            self.budget.preview_scope(UEI, KEY + '-new')
        self.assertEqual(self.budget.path.read_bytes(), before)

    def test_wrong_key_and_sidecars_block(self):
        self.budget.initialize(approved=True)
        before = self.budget.path.read_bytes()
        self.load.return_value = b'x' * 32
        with self.assertRaisesRegex(ValueError, 'SAM_SEAL_MISMATCH'):
            self.budget.preview_scope(UEI, KEY)
        self.load.return_value = SECRET
        sidecar = self.budget.path.with_name(self.budget.path.name + '-journal')
        sidecar.write_bytes(b'synthetic-recovery-marker')
        with self.assertRaisesRegex(PermissionError, 'SAM_SCOPE_HISTORY_REVIEW_REQUIRED'):
            self.budget.preview_scope(UEI, KEY)
        self.assertEqual(sidecar.read_bytes(), b'synthetic-recovery-marker')
        self.assertEqual(self.budget.path.read_bytes(), before)

    def test_actual_guard_halt_owner_and_no_authority(self):
        self.budget.initialize(approved=True)
        with RuntimeGuard(self.root, clock=lambda: NOW) as guard:
            with self.assertRaises(PermissionError):
                guard.preview_sam_registration_scope(UEI, KEY)
            guard.resume()
            with ThreadPoolExecutor(max_workers=1) as pool:
                with self.assertRaises(PermissionError):
                    pool.submit(guard.preview_sam_registration_scope, UEI, KEY).result()
            token = guard.prepare_sam_registration_consent(SCOPE['task'], SCOPE['binding'])
            self.assertEqual(guard.preview_sam_registration_scope(UEI, KEY),
                             dict(SCOPE, external_authority=False, dispatch_enabled=False))
            with self.assertRaises(PermissionError):
                guard.consume_sam_registration_consent(token, confirmed=True, **SCOPE)
            self.assertEqual(self.budget.inspect(NOW)['reservation_count'], 0)

    def test_guard_redacts_storage_exception(self):
        with RuntimeGuard(self.root, clock=lambda: NOW) as guard:
            guard.resume()
            self.load.side_effect = OSError('synthetic-sensitive-path')
            with self.assertRaisesRegex(PermissionError, '^SAM_SCOPE_NOT_AVAILABLE$'):
                guard.preview_sam_registration_scope(UEI, KEY)
            self.assertFalse(self.budget.path.exists())

    def test_canonical_consent_revalidates_and_modes_do_not_mix(self):
        self.budget.initialize(approved=True)
        with RuntimeGuard(self.root, clock=lambda: NOW) as guard:
            guard.resume()
            token = guard.prepare_canonical_sam_registration_consent(UEI, KEY)
            with self.assertRaises(PermissionError):
                guard.consume_sam_registration_consent(token, confirmed=True, **SCOPE)
            with self.assertRaises(PermissionError):
                guard.consume_canonical_sam_registration_consent(
                    token, uei=UEI, api_key=KEY, confirmed=True)
            token = guard.prepare_sam_registration_consent(**SCOPE)
            with self.assertRaises(PermissionError):
                guard.consume_canonical_sam_registration_consent(
                    token, uei=UEI, api_key=KEY, confirmed=True)
            token = guard.prepare_canonical_sam_registration_consent(UEI, KEY)
            with ThreadPoolExecutor(max_workers=1) as pool:
                with self.assertRaises(PermissionError):
                    pool.submit(guard.consume_canonical_sam_registration_consent,
                                token, uei=UEI, api_key=KEY, confirmed=True).result()
            self.assertEqual(guard.consume_canonical_sam_registration_consent(
                token, uei=UEI, api_key=KEY, confirmed=True),
                dict(consent_matched=True, external_authority=False, dispatch_enabled=False))
            self.assertEqual(self.budget.inspect(NOW)['reservation_count'], 0)

    def test_canonical_consent_blocks_changed_history_and_wrong_key(self):
        self.budget.initialize(approved=True)
        with RuntimeGuard(self.root, clock=lambda: NOW) as guard:
            guard.resume()
            token = guard.prepare_canonical_sam_registration_consent(UEI, KEY)
            with self.assertRaisesRegex(PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
                guard.consume_canonical_sam_registration_consent(
                    token, uei=UEI, api_key=KEY + '-new', confirmed=True)
            token = guard.prepare_canonical_sam_registration_consent(UEI, KEY)
            self.budget.reserve(NOW, **SCOPE, **PERMIT)
            with self.assertRaisesRegex(PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
                guard.consume_canonical_sam_registration_consent(
                    token, uei=UEI, api_key=KEY, confirmed=True)
            self.assertEqual(self.budget.inspect(NOW)['reservation_count'], 1)

    def test_completed_retry_invalidates_old_consent_even_when_query_unchanged(self):
        self.budget.initialize(approved=True)
        with RuntimeGuard(self.root, clock=lambda: NOW) as guard:
            guard.resume()
            before = self.budget.path.read_bytes()
            pin = self.budget.preview_consent_scope(UEI, KEY)
            self.assertEqual(pin, self.budget.preview_consent_scope(UEI, KEY))
            self.assertNotEqual(pin['binding'], SCOPE['binding'])
            self.assertEqual(self.budget.path.read_bytes(), before)
            token = guard.prepare_canonical_sam_registration_consent(UEI, KEY)
            reservation = self.budget.reserve(NOW, **SCOPE, **PERMIT)
            self.budget.finish(reservation, NOW, 'FAILED', **SCOPE)
            self.assertEqual(self.budget.preview_scope(UEI, KEY), SCOPE)
            self.assertNotEqual(self.budget.preview_consent_scope(UEI, KEY), pin)
            with self.assertRaisesRegex(PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
                guard.consume_canonical_sam_registration_consent(
                    token, uei=UEI, api_key=KEY, confirmed=True)
            fresh = guard.prepare_canonical_sam_registration_consent(UEI, KEY)
            before = self.budget.path.read_bytes()
            self.assertEqual(guard.consume_canonical_sam_registration_consent(
                fresh, uei=UEI, api_key=KEY, confirmed=True),
                dict(consent_matched=True, external_authority=False, dispatch_enabled=False))
            self.assertEqual(self.budget.path.read_bytes(), before)
            self.assertEqual(self.budget.inspect(NOW)['reservation_count'], 1)

    def test_reservation_readiness_is_read_only_and_rejects_stale_pin(self):
        self.budget.initialize(approved=True)
        old = self.budget.preview_consent_scope(UEI, KEY)['binding']
        before = self.budget.path.read_bytes()
        self.assertEqual(self.budget.preview_reservation_readiness(
            UEI, KEY, expected_binding=old, now=NOW),
            dict(local_readiness=True, external_authority=False, dispatch_enabled=False))
        self.assertEqual(self.budget.path.read_bytes(), before)
        token = self.budget.reserve(NOW, **SCOPE, **PERMIT)
        self.budget.finish(token, NOW, 'FAILED', **SCOPE)
        later = NOW + timedelta(seconds=60)
        before = self.budget.path.read_bytes()
        with self.assertRaisesRegex(PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
            self.budget.preview_reservation_readiness(
                UEI, KEY, expected_binding=old, now=later)
        fresh = self.budget.preview_consent_scope(UEI, KEY)['binding']
        with self.assertRaisesRegex(PermissionError, '^SAM_BUDGET_OPEN_OR_COOLDOWN$'):
            self.budget.preview_reservation_readiness(
                UEI, KEY, expected_binding=fresh, now=later - timedelta(seconds=1))
        self.assertTrue(self.budget.preview_reservation_readiness(
            UEI, KEY, expected_binding=fresh, now=later)['local_readiness'])
        self.assertEqual(self.budget.path.read_bytes(), before)
        self.assertEqual(self.budget.inspect(later)['reservation_count'], 1)

    def test_runtime_readiness_preserves_no_authority_and_invalidates_consent(self):
        self.budget.initialize(approved=True)
        current = [NOW]
        with RuntimeGuard(self.root, clock=lambda: current[0]) as guard:
            with self.assertRaises(PermissionError):
                guard.preview_sam_registration_readiness(UEI, KEY)
            guard.resume()
            token = guard.prepare_canonical_sam_registration_consent(UEI, KEY)
            with ThreadPoolExecutor(max_workers=1) as pool:
                with self.assertRaises(PermissionError):
                    pool.submit(guard.preview_sam_registration_readiness, UEI, KEY).result()
            before = self.budget.path.read_bytes()
            self.assertEqual(guard.preview_sam_registration_readiness(UEI, KEY),
                             dict(local_readiness=True, external_authority=False,
                                  dispatch_enabled=False))
            self.assertEqual(self.budget.path.read_bytes(), before)
            with self.assertRaises(PermissionError):
                guard.consume_canonical_sam_registration_consent(
                    token, uei=UEI, api_key=KEY, confirmed=True)
            reservation = self.budget.reserve(NOW, **SCOPE, **PERMIT)
            self.budget.finish(reservation, NOW, 'FAILED', **SCOPE)
            before = self.budget.path.read_bytes()
            with self.assertRaisesRegex(PermissionError, '^SAM_READINESS_NOT_AVAILABLE$'):
                guard.preview_sam_registration_readiness(UEI, KEY)
            current[0] = NOW + timedelta(seconds=60)
            self.assertTrue(guard.preview_sam_registration_readiness(UEI, KEY)['local_readiness'])
            self.assertEqual(self.budget.path.read_bytes(), before)
            self.assertEqual(self.budget.inspect(current[0])['reservation_count'], 1)
