from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from nexus_exchange.sam_registration_binding import BoundRegistrationBudget, request_binding
from nexus_exchange.sam_registration_scope import canonical_registration_scope

NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)
SECRET = b'k' * 32
UEI = 'ZZZZ12345678'
KEY = 'synthetic-key-123'
PERMIT = dict(approved=True, quota_confirmed=True, halt_check=lambda: False)


class RegistrationScopeTests(unittest.TestCase):
    def setUp(self):
        self.scope = canonical_registration_scope(SECRET, UEI, KEY)

    def test_exact_binding_and_stable_task(self):
        self.assertEqual(set(self.scope), {'task', 'binding'})
        self.assertRegex(self.scope['task'], r'\A[0-9a-f]{32}\Z')
        self.assertEqual(self.scope['binding'], request_binding(SECRET, UEI, KEY))
        self.assertEqual(self.scope, canonical_registration_scope(SECRET, UEI, KEY))
        self.assertNotEqual(self.scope['task'], self.scope['binding'][:32])

    def test_key_rotation_does_not_reset_task(self):
        changed = canonical_registration_scope(SECRET, UEI, KEY + '-new')
        self.assertEqual(changed['task'], self.scope['task'])
        self.assertNotEqual(changed['binding'], self.scope['binding'])

    def test_other_entity_or_secret_changes_task(self):
        for secret, uei in ((b'x' * 32, UEI), (SECRET, 'AAAA12345678')):
            other = canonical_registration_scope(secret, uei, KEY)
            self.assertNotEqual(other['task'], self.scope['task'])
            self.assertNotEqual(other['binding'], self.scope['binding'])

    def test_invalid_inputs_are_redacted(self):
        for args in ((b'x', UEI, KEY), (SECRET, UEI.lower(), KEY),
                     (SECRET, UEI, 'invalid!'), (SECRET, UEI, None),
                     (SECRET, UEI, UEI), (SECRET, UEI + '\n', KEY)):
            with self.subTest(args=args):
                with self.assertRaisesRegex(ValueError, '^SAM_BINDING_INVALID$'):
                    canonical_registration_scope(*args)

    def test_three_attempts_across_restarts_and_days(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'budget.db'
            BoundRegistrationBudget(path).initialize()
            for day in range(3):
                now = NOW + timedelta(days=day)
                budget = BoundRegistrationBudget(path)
                scope = canonical_registration_scope(SECRET, UEI, KEY)
                token = budget.reserve(now, **scope, **PERMIT)
                budget.claim(token, now, **scope, **PERMIT)
                budget.finish(token, now, 'FAILED', **scope)
            with self.assertRaisesRegex(PermissionError, 'SAM_BINDING_TASK_BLOCKED'):
                BoundRegistrationBudget(path).reserve(NOW + timedelta(days=4), **self.scope, **PERMIT)
            raw = path.read_bytes()
            for value in (SECRET, UEI.encode(), KEY.encode()):
                self.assertNotIn(value, raw)

    def test_changed_key_cannot_retry_existing_task(self):
        with TemporaryDirectory() as folder:
            budget = BoundRegistrationBudget(Path(folder) / 'budget.db')
            budget.initialize()
            token = budget.reserve(NOW, **self.scope, **PERMIT)
            budget.finish(token, NOW, 'FAILED', **self.scope)
            changed = canonical_registration_scope(SECRET, UEI, KEY + '-new')
            with self.assertRaisesRegex(PermissionError, 'SAM_BINDING_TASK_BLOCKED'):
                budget.reserve(NOW + timedelta(days=1), **changed, **PERMIT)

    def test_review_required_does_not_reopen_task(self):
        with TemporaryDirectory() as folder:
            budget = BoundRegistrationBudget(Path(folder) / 'budget.db')
            budget.initialize()
            token = budget.reserve(NOW, **self.scope, **PERMIT)
            budget.claim(token, NOW, **self.scope, **PERMIT)
            budget.finish(token, NOW, 'REVIEW_REQUIRED', **self.scope)
            with self.assertRaisesRegex(PermissionError, 'SAM_BINDING_TASK_BLOCKED'):
                budget.reserve(NOW + timedelta(days=1), **self.scope, **PERMIT)


if __name__ == '__main__':
    unittest.main()
