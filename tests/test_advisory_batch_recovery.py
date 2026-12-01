import sqlite3
import unittest
from datetime import timedelta
from unittest.mock import patch

import test_advisory_attempts as fixtures
from test_advisory_attempts import NOW, PLAN
from nexus_exchange.advisory_attempts import AdvisoryAttemptStore


class BatchRecoveryTests(unittest.TestCase):
    setUp = fixtures.AdvisoryAttemptTests.setUp
    reserve = fixtures.AdvisoryAttemptTests.reserve
    fail = fixtures.AdvisoryAttemptTests.fail

    def test_recover_all_preserves_terminal_records_and_escalates_third(self):
        with AdvisoryAttemptStore(self.path) as store:
            for _ in range(2):
                r = self.reserve(store)
                self.fail(store, r['ticket'])
            self.reserve(store)
            second = 'e' * 64
            self.snapshot['plan_id'] = second
            self.reserve(store)
            done = 'f' * 64
            self.snapshot['plan_id'] = done
            r = self.reserve(store)
            store.complete(r['ticket'], r['request'], self.snapshot,
                           b'owned fixture response', now=NOW, approved=True,
                           halted=False, worker_drained=True)
            self.assertEqual(store._runtime_pending(now=NOW), 2)
            self.assertEqual(store._runtime_recover_all(now=NOW), dict(recovered=2, escalated=1))
            self.assertEqual(store._runtime_pending(now=NOW), 0)
            self.assertEqual(store.status(PLAN, halted=False)['state'], 'ESCALATED')
            self.assertEqual(store.status(second, halted=False)['state'], 'INTERRUPTED')
            self.assertEqual(store.status(done, halted=False)['state'], 'REVIEWED')
            self.assertEqual(store._runtime_recover_all(now=NOW), dict(recovered=0, escalated=0))

    def test_batch_recovery_rolls_back_on_later_failure(self):
        with AdvisoryAttemptStore(self.path) as store:
            self.reserve(store)
            second = 'f' * 64
            self.snapshot['plan_id'] = second
            self.reserve(store)
            query = "SELECT plan_id,payload,digest FROM main.advisory_attempts_v1 ORDER BY plan_id"
            before = store.db.execute(query).fetchall()
            store.db.execute("CREATE TABLE fixture_unique(value TEXT PRIMARY KEY)")
            store.db.execute("INSERT INTO fixture_unique VALUES ('owned')")
            original_write = store._write
            written = []

            def fail_after_second_write(record, **kwargs):
                original_write(record, **kwargs)
                plan = record['plan_id']
                self.assertTrue(store.db.in_transaction)
                self.assertEqual(store._require(plan)['attempts'][-1]['state'], 'INTERRUPTED')
                written.append(plan)
                if plan == second:
                    # An actual SQL constraint failure after both real ledger updates.
                    # Do not introduce or bypass an unexpected ledger trigger.
                    store.db.execute("INSERT INTO fixture_unique VALUES ('owned')")

            with patch.object(store, '_write', side_effect=fail_after_second_write):
                with self.assertRaises(sqlite3.IntegrityError):
                    store._runtime_recover_all(now=NOW)
            self.assertEqual(written, [PLAN, second])
            self.assertFalse(store.db.in_transaction)
            self.assertEqual(store.db.execute(query).fetchall(), before)
            for plan in (PLAN, second):
                self.assertEqual(store.status(plan, halted=False)['state'], 'RESERVED')
            self.assertEqual(store._runtime_pending(now=NOW), 2)
            # Explicit later recovery is possible; no automatic retry or budget reset.
            self.assertEqual(store._runtime_recover_all(now=NOW), dict(recovered=2, escalated=0))
            self.assertEqual(store._runtime_pending(now=NOW), 0)
            for plan in (PLAN, second):
                status = store.status(plan, halted=False)
                self.assertEqual(status['state'], 'INTERRUPTED')
                self.assertEqual(status['attempts_used'], 1)

    def test_batch_rejects_unexpected_main_and_temp_triggers_before_writing(self):
        with AdvisoryAttemptStore(self.path) as store:
            self.reserve(store)
            second = 'f' * 64
            self.snapshot['plan_id'] = second
            self.reserve(store)
            query = "SELECT plan_id,payload,digest FROM main.advisory_attempts_v1 ORDER BY plan_id"
            before = store.db.execute(query).fetchall()
            store.db.execute("CREATE TABLE fixture_effect(value TEXT)")
            for prefix, schema in (('', 'main'), ('TEMP ', 'temp')):
                with self.subTest(schema=schema):
                    store.db.execute(f"CREATE {prefix}TRIGGER reject_batch AFTER UPDATE ON main.advisory_attempts_v1 "
                                     "BEGIN INSERT INTO fixture_effect VALUES ('unexpected'); END")
                    with patch.object(store, '_write', wraps=store._write) as write:
                        with self.assertRaisesRegex(ValueError, 'unexpected advisory ledger trigger'):
                            store._runtime_recover_all(now=NOW)
                        write.assert_not_called()
                    self.assertFalse(store.db.in_transaction)
                    self.assertEqual(store.db.execute(query).fetchall(), before)
                    self.assertEqual(store.db.execute("SELECT COUNT(*) FROM fixture_effect").fetchone(), (0,))
                    self.assertEqual(store._runtime_pending(now=NOW), 2)
                    store.db.execute(f"DROP TRIGGER {schema}.reject_batch")
            self.assertEqual(store._runtime_recover_all(now=NOW), dict(recovered=2, escalated=0))
            self.assertEqual(store._runtime_pending(now=NOW), 0)

    def test_batch_fails_closed_on_capacity_corruption_or_future_clock(self):
        with AdvisoryAttemptStore(self.path) as store:
            self.reserve(store)
            second = 'f' * 64
            self.snapshot['plan_id'] = second
            self.reserve(store, now=NOW + timedelta(seconds=1))
            with self.assertRaises(ValueError):
                store._runtime_recover_all(now=NOW)
            with patch('nexus_exchange.advisory_attempts.MAX_TASKS', 1):
                with self.assertRaises(ValueError):
                    store._runtime_pending(now=NOW + timedelta(seconds=1))
            self.assertEqual(store.status(PLAN, halted=False)['state'], 'RESERVED')
            store.db.execute("UPDATE advisory_attempts_v1 SET payload='{}' WHERE plan_id=?", (second,))
            with self.assertRaises(ValueError):
                store._runtime_recover_all(now=NOW + timedelta(seconds=1))
            self.assertEqual(store.status(PLAN, halted=False)['state'], 'RESERVED')
