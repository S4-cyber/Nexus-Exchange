from datetime import datetime, timezone
from unittest import TestCase

from nexus_exchange import sam_registration_preflight as preflight
from nexus_exchange.sam_registration_scope import canonical_registration_scope

SECRET = b'k' * 32
UEI = 'ZZZZ12345678'
KEY = 'synthetic-key-123'
SCOPE = canonical_registration_scope(SECRET, UEI, KEY)
RESULT = dict(local_readiness=True, external_authority=False, dispatch_enabled=False)


def at(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc)


def row():
    return (1, 'a' * 32, 100, 120, 'FAILED', SCOPE['task'], SCOPE['binding'], 100)


class ConsentReadinessTests(TestCase):
    def pin(self, rows):
        return preflight.check_consent_scope_history(SECRET, UEI, KEY, rows)['binding']

    def readiness(self, rows, stamp, pin):
        return preflight.check_consent_reservation_readiness(
            SECRET, UEI, KEY, rows, expected_binding=pin, now=at(stamp))

    def test_empty_history_is_observation_only(self):
        self.assertEqual(self.readiness([], 100, self.pin([])), RESULT)

    def test_exact_cooldown_boundary(self):
        rows = [row()]
        pin = self.pin(rows)
        for stamp in (119, 120, 179):
            with self.subTest(stamp=stamp), self.assertRaisesRegex(
                    PermissionError, '^SAM_BUDGET_OPEN_OR_COOLDOWN$'):
                self.readiness(rows, stamp, pin)
        self.assertEqual(self.readiness(rows, 180, pin), RESULT)

    def test_changed_history_or_wrong_domain_denied(self):
        rows = [row()]
        for pin in (self.pin([]), SCOPE['binding'], 'f' * 64):
            with self.subTest(pin=pin), self.assertRaisesRegex(
                    PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
                self.readiness(rows, 180, pin)

    def test_invalid_pin_denied(self):
        for pin in (None, True, b'a' * 64, 'é' * 64, 'A' * 64, 'a' * 63):
            with self.subTest(pin=pin), self.assertRaisesRegex(
                    PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
                self.readiness([], 100, pin)

    def test_non_utc_clock_denied(self):
        with self.assertRaisesRegex(ValueError, '^SAM_BUDGET_CLOCK_INVALID$'):
            preflight.check_consent_reservation_readiness(
                SECRET, UEI, KEY, [], expected_binding=self.pin([]),
                now=datetime(2026, 12, 10))
