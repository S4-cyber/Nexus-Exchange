from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from nexus_exchange.sam_registration_budget import RegistrationBudget
from nexus_exchange.sam_registration_binding import BoundRegistrationBudget, request_binding

NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)
TASK = 'a' * 32
OTHER = 'b' * 32
SECRET = b'k' * 32
UEI = 'ZZZZ12345678'
KEY = 'synthetic-key-123'


class BindingTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'budget.db'
        self.budget = BoundRegistrationBudget(self.path)
        self.budget.initialize()
        self.binding = request_binding(SECRET, UEI, KEY)
        self.permit = dict(approved=True, quota_confirmed=True, halt_check=lambda: False)

    def reserve(self, now=NOW, task=TASK, binding=None, **changes):
        permit = dict(self.permit, **changes)
        return self.budget.reserve(now, task=task, binding=binding or self.binding, **permit)

    def claim(self, token, now=NOW, task=TASK, binding=None, **changes):
        permit = dict(self.permit, **changes)
        return self.budget.claim(token, now, task=task, binding=binding or self.binding, **permit)

    def finish(self, token, now=NOW, task=TASK, binding=None, outcome='FAILED'):
        self.budget.finish(token, now, outcome, task=task, binding=binding or self.binding)

    def test_hmac_exact_request_and_redacted_validation(self):
        self.assertEqual(self.binding, request_binding(SECRET, UEI, KEY))
        for args in ((b'x'*32, UEI, KEY), (SECRET, 'AAAA12345678', KEY), (SECRET, UEI, KEY+'x')):
            self.assertNotEqual(self.binding, request_binding(*args))
        for args in ((b'x', UEI, KEY), (SECRET, 'invalid', KEY), (SECRET, UEI, 'secret!')):
            with self.assertRaisesRegex(ValueError, '^SAM_BINDING_INVALID$'):
                request_binding(*args)
        self.assertEqual(len(self.binding), 64)

    def test_claim_exact_binding_and_one_time_across_restart(self):
        token = self.reserve()
        for task, binding in ((OTHER, self.binding), (TASK, 'f'*64)):
            with self.assertRaises(PermissionError):
                self.claim(token, task=task, binding=binding)
        with self.assertRaises(PermissionError):
            self.claim('f'*32)
        self.claim(token)
        self.budget = BoundRegistrationBudget(self.path)
        with self.assertRaises(PermissionError):
            self.claim(token)
        with self.assertRaises(PermissionError):
            self.finish(token, task=OTHER)
        self.finish(token)
        with self.assertRaises(PermissionError):
            self.claim(token)

    def test_per_task_ceiling_survives_day_windows_and_restart(self):
        for i in range(3):
            now = NOW + timedelta(days=i)
            token = self.reserve(now)
            self.claim(token, now)
            self.finish(token, now)
            self.budget = BoundRegistrationBudget(self.path)
        with self.assertRaises(PermissionError):
            self.reserve(NOW+timedelta(days=4))
        self.reserve(NOW+timedelta(days=4), task=OTHER)

    def test_task_identity_cannot_change_and_terminal_outcomes_stop(self):
        token = self.reserve()
        self.claim(token)
        self.finish(token)
        with self.assertRaises(PermissionError):
            self.reserve(NOW+timedelta(minutes=1), binding='f'*64)
        now = NOW+timedelta(minutes=1)
        token = self.reserve(now)
        self.claim(token, now)
        self.finish(token, now, outcome='REVIEW_REQUIRED')
        with self.assertRaises(PermissionError):
            self.reserve(NOW+timedelta(days=1))

    def test_claim_requires_current_consent_time_and_halt(self):
        token = self.reserve()
        for changes in ({'approved':False}, {'quota_confirmed':None}, {'halt_check':lambda:True}):
            with self.assertRaises(PermissionError):
                self.claim(token, **changes)
        for now in (NOW-timedelta(seconds=1), NOW+timedelta(seconds=31)):
            with self.assertRaises(PermissionError):
                self.claim(token, now)
        with self.assertRaises(PermissionError):
            self.finish(token, outcome='REVIEW_REQUIRED')
        self.finish(token, NOW+timedelta(seconds=31), outcome='INTERRUPTED')
        with self.assertRaises(PermissionError):
            self.reserve(NOW+timedelta(days=1))

    def test_concurrent_claim_one_winner(self):
        token = self.reserve()
        def attempt(_):
            try:
                BoundRegistrationBudget(self.path).claim(token, NOW, task=TASK,
                    binding=self.binding, **self.permit)
                return True
            except PermissionError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(attempt, range(2))), 1)
        self.finish(token)

    def test_legacy_schema_refused_without_reset(self):
        legacy = Path(self.temp.name) / 'legacy.db'
        RegistrationBudget(legacy).initialize()
        with self.assertRaises(ValueError):
            BoundRegistrationBudget(legacy).reserve(NOW, task=TASK, binding=self.binding, **self.permit)
        with self.assertRaises(FileExistsError):
            BoundRegistrationBudget(legacy).initialize()
        with closing(sqlite3.connect(legacy)) as db:
            self.assertEqual(len(db.execute('PRAGMA table_info(reservations)').fetchall()), 5)

    def test_raw_identifiers_absent_and_semantic_drift_rejected(self):
        token = self.reserve()
        self.claim(token)
        self.finish(token)
        raw = self.path.read_bytes()
        self.assertNotIn(UEI.encode(), raw)
        self.assertNotIn(KEY.encode(), raw)
        self.assertNotIn(SECRET, raw)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('UPDATE reservations SET claimed=reserved+31')
        with self.assertRaises(ValueError):
            self.reserve(NOW+timedelta(minutes=1))


if __name__ == '__main__':
    unittest.main()
