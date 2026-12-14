from contextlib import contextmanager
from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import Mock, patch

from nexus_exchange.runtime_guard import RuntimeGuard

NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)
UEI = 'ZZZZ12345678'
KEY = 'synthetic-key-123'
PIN = 'a' * 64
RESULT = dict(local_readiness=True, external_authority=False, dispatch_enabled=False)


class Harness:
    def __init__(self):
        self._directory = 'synthetic-directory'
        self._clock = Mock(return_value=NOW)
        self._sam_consent_revision = Mock(return_value=7)
        self.busy = False

    @contextmanager
    def _sam_consent_operation(self):
        if self.busy:
            raise PermissionError('SAM_CONSENT_NOT_MATCHED')
        self.busy = True
        try:
            yield
        finally:
            self.busy = False

    def preview(self):
        return RuntimeGuard.preview_sam_registration_readiness(self, UEI, KEY)


class RuntimeSamReadinessTests(TestCase):
    def setUp(self):
        self.guard = Harness()
        factory = patch('nexus_exchange.sam_registration_seal.SealedRegistrationBudget')
        self.factory = factory.start()
        self.addCleanup(factory.stop)
        self.budget = self.factory.return_value
        self.budget.preview_consent_scope.return_value = {'binding': PIN}
        self.budget.preview_reservation_readiness.return_value = RESULT.copy()

    def test_fresh_readiness_is_not_authority(self):
        self.assertEqual(self.guard.preview(), RESULT)
        self.factory.assert_called_once_with(self.guard._directory)
        self.budget.preview_consent_scope.assert_called_once_with(UEI, KEY)
        self.budget.preview_reservation_readiness.assert_called_once_with(
            UEI, KEY, expected_binding=PIN, now=NOW)
        self.assertEqual(self.guard._sam_consent_revision.call_count, 3)
        self.budget.reserve.assert_not_called()
        self.budget.claim.assert_not_called()
        self.assertFalse(self.guard.busy)

    def test_state_change_before_ledger_access_denies(self):
        self.guard._sam_consent_revision.side_effect = [7, 8]
        with self.assertRaisesRegex(PermissionError, '^SAM_READINESS_NOT_AVAILABLE$'):
            self.guard.preview()
        self.factory.assert_not_called()
        self.assertFalse(self.guard.busy)

    def test_state_change_after_ledger_access_denies(self):
        self.guard._sam_consent_revision.side_effect = [7, 7, 8]
        with self.assertRaisesRegex(PermissionError, '^SAM_READINESS_NOT_AVAILABLE$'):
            self.guard.preview()
        self.assertFalse(self.guard.busy)

    def test_error_redaction_and_guard_recovery(self):
        for error in (PermissionError('sensitive pin'), OSError('sensitive path'),
                      ValueError('sensitive key'), KeyError('sensitive field')):
            self.budget.preview_consent_scope.side_effect = error
            with self.subTest(error=type(error)), self.assertRaisesRegex(
                    PermissionError, '^SAM_READINESS_NOT_AVAILABLE$'):
                self.guard.preview()
            self.assertFalse(self.guard.busy)
        self.budget.preview_consent_scope.side_effect = None
        self.assertEqual(self.guard.preview(), RESULT)

    def test_invalid_readiness_results_deny(self):
        for result in (None, {}, dict(RESULT, external_authority=True),
                       dict(RESULT, dispatch_enabled=0), dict(RESULT, local_readiness=1),
                       dict(RESULT, extra=True)):
            self.budget.preview_reservation_readiness.return_value = result
            with self.subTest(result=result), self.assertRaisesRegex(
                    PermissionError, '^SAM_READINESS_NOT_AVAILABLE$'):
                self.guard.preview()
        self.assertFalse(self.guard.busy)

    def test_nested_readiness_rejected_without_losing_guard(self):
        def nested(*args):
            with self.assertRaisesRegex(PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
                self.guard.preview()
            self.assertTrue(self.guard.busy)
            return {'binding': PIN}
        self.budget.preview_consent_scope.side_effect = nested
        self.assertEqual(self.guard.preview(), RESULT)
        self.assertFalse(self.guard.busy)
