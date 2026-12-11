import sqlite3
import unittest
from threading import get_ident
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexus_exchange.sam_registration_budget import RegistrationBudget

NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        # Retain every fixture-thread connection until cleanup so refcounting
        # cannot mask a missing close on POSIX. Windows refuses to unlink an
        # open database; assert the same lifetime contract on every platform.
        connections = []
        real_connect = sqlite3.connect
        fixture_thread = get_ident()

        def track_connect(*args, **kwargs):
            db = real_connect(*args, **kwargs)
            if get_ident() == fixture_thread:
                connections.append(db)
            return db

        def check_closed():
            leaked = 0
            for db in connections:
                try:
                    db.execute('SELECT 1')
                except sqlite3.ProgrammingError:
                    pass  # Closed connection.
                else:
                    leaked += 1
                finally:
                    db.close()
            self.assertEqual(leaked, 0, 'SQLite connections leaked before fixture cleanup')

        self.addCleanup(check_closed)
        patcher = patch('sqlite3.connect', side_effect=track_connect)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.path = Path(self.temp.name) / 'sam-budget.sqlite3'
        self.budget = RegistrationBudget(self.path)
        self.budget.initialize()

    def reserve(self, now=NOW, **overrides):
        args = dict(approved=True, quota_confirmed=True, halt_check=lambda: False)
        args.update(overrides)
        return self.budget.reserve(now, **args)

    def test_restart_retains_unresolved_reservation(self):
        token = self.reserve()
        self.budget = RegistrationBudget(self.path)
        with self.assertRaises(PermissionError):
            self.reserve(NOW + timedelta(days=2))
        self.budget.finish(token, NOW + timedelta(days=2), 'INTERRUPTED')
        with self.assertRaises(PermissionError):
            self.reserve(NOW + timedelta(days=2, seconds=59))
        self.reserve(NOW + timedelta(days=2, seconds=60))

    def test_rolling_budget_counts_failures_and_interruption(self):
        for i, outcome in enumerate(('FAILED', 'INTERRUPTED', 'REVIEW_REQUIRED')):
            stamp = NOW + timedelta(seconds=60*i)
            self.budget.finish(self.reserve(stamp), stamp, outcome)
        with self.assertRaises(PermissionError):
            self.reserve(NOW + timedelta(hours=23, minutes=59))
        self.reserve(NOW + timedelta(days=1))

    def test_denied_inputs_do_not_consume_budget(self):
        for args in ({'approved': 1}, {'quota_confirmed': None},
                     {'halt_check': lambda: None}, {'halt_check': lambda: True}):
            with self.assertRaises(PermissionError):
                self.reserve(**args)
        calls = iter((False, True))
        with self.assertRaises(PermissionError):
            self.reserve(halt_check=lambda: next(calls))
        self.reserve()

    def test_invalid_time_and_ticket_cannot_reopen(self):
        with self.assertRaises(ValueError):
            self.reserve(NOW.replace(tzinfo=None))
        token = self.reserve()
        for other, stamp, outcome in [('a'*32, NOW, 'FAILED'),
                                      (token, NOW-timedelta(seconds=1), 'FAILED'),
                                      (token, NOW, 'APPROVED')]:
            with self.assertRaises((ValueError, PermissionError)):
                self.budget.finish(other, stamp, outcome)
        self.budget.finish(token, NOW, 'FAILED')
        with self.assertRaises(PermissionError):
            self.budget.finish(token, NOW, 'FAILED')
        with self.assertRaises(PermissionError):
            self.reserve(NOW-timedelta(seconds=1))

    def test_missing_or_existing_file_is_not_reset(self):
        with self.assertRaises(FileExistsError):
            self.budget.initialize()
        self.path.unlink()
        with self.assertRaises((OSError, ValueError)):
            self.reserve()
        self.assertFalse(self.path.exists())

    def test_concurrent_reservation_has_one_winner(self):
        def attempt(_):
            try:
                return RegistrationBudget(self.path).reserve(NOW, approved=True,
                    quota_confirmed=True, halt_check=lambda: False)
            except PermissionError:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            tokens = list(pool.map(attempt, range(2)))
        self.assertEqual(sum(x is not None for x in tokens), 1)

    def test_schema_drift_and_invalid_history_fail_closed(self):
        token = self.reserve()
        self.budget.finish(token, NOW, 'FAILED')
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE reservations SET outcome='APPROVED'")
        with self.assertRaises(ValueError):
            self.reserve(NOW + timedelta(minutes=1))
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE reservations SET outcome='FAILED'")
            db.execute('CREATE TABLE unexpected (value TEXT)')
        with self.assertRaises(ValueError):
            self.reserve(NOW + timedelta(minutes=1))

    def test_no_identifiers_or_raw_provider_content_in_ledger(self):
        token = self.reserve()
        self.budget.finish(token, NOW, 'REVIEW_REQUIRED')
        with closing(sqlite3.connect(self.path)) as db, db:
            row = db.execute('SELECT * FROM reservations').fetchone()
        self.assertEqual(row, (1, token, int(NOW.timestamp()), int(NOW.timestamp()), 'REVIEW_REQUIRED'))


if __name__ == '__main__':
    unittest.main()
