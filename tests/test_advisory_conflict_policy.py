"""Actual ledger mutation regression against schema-level replacement policies."""
import sqlite3
import unittest
from unittest.mock import patch

import test_advisory_attempts as fixtures
from test_advisory_attempts import NOW, PLAN
from nexus_exchange.advisory_attempts import AdvisoryAttemptStore

SECOND = 'f' * 64


class AdvisoryConflictTests(unittest.TestCase):
    setUp = fixtures.AdvisoryAttemptTests.setUp
    reserve = fixtures.AdvisoryAttemptTests.reserve
    fail = fixtures.AdvisoryAttemptTests.fail

    def schema(self, store, expression):
        # Synthetic pre-existing schema, not a migration or a supported format.
        store.db.execute('DROP TABLE main.advisory_attempts_v1')
        store.db.execute(
            'CREATE TABLE main.advisory_attempts_v1('
            'plan_id TEXT PRIMARY KEY, payload TEXT NOT NULL, digest TEXT NOT NULL,'
            'bucket TEXT GENERATED ALWAYS AS (' + expression +
            ') STORED UNIQUE ON CONFLICT REPLACE)')

    def rows(self, store):
        return store.db.execute(
            'SELECT plan_id,payload,digest FROM main.advisory_attempts_v1 ORDER BY plan_id'
        ).fetchall()

    def test_reservation_conflict_preserves_other_plans_budget(self):
        with AdvisoryAttemptStore(self.path) as store:
            self.schema(store, "'shared'")
            self.reserve(store)
            before = self.rows(store)
            self.snapshot['plan_id'] = SECOND
            with self.assertRaises(sqlite3.IntegrityError):
                self.reserve(store)
            self.assertFalse(store.db.in_transaction)
            self.assertEqual(self.rows(store), before)
            self.assertEqual(store.preview_budget(PLAN, halted=False)['state'], 'RESERVED')
            self.assertEqual(store.preview_budget(SECOND, halted=False)['state'], 'NOT_STARTED')
        with AdvisoryAttemptStore(self.path, existing_only=True) as store:
            self.assertEqual(store.status(PLAN, halted=False)['attempts_used'], 1)

    def test_failure_conflict_preserves_both_plans(self):
        with AdvisoryAttemptStore(self.path) as store:
            self.schema(store, """CASE WHEN instr(payload, '"state":"FAILED"') > 0
                THEN 'shared' ELSE plan_id END""")
            first = self.reserve(store)
            self.fail(store, first['ticket'])
            self.snapshot['plan_id'] = SECOND
            second = self.reserve(store)
            before = self.rows(store)
            with self.assertRaises(sqlite3.IntegrityError):
                self.fail(store, second['ticket'])
            self.assertFalse(store.db.in_transaction)
            self.assertEqual(self.rows(store), before)
            self.assertEqual(store.status(PLAN, halted=False)['state'], 'FAILED')
            self.assertEqual(store.status(SECOND, halted=False)['state'], 'RESERVED')

    def test_batch_conflict_rolls_back_earlier_real_write(self):
        with AdvisoryAttemptStore(self.path) as store:
            self.schema(store, """CASE WHEN instr(payload, '"state":"INTERRUPTED"') > 0
                THEN 'shared' ELSE plan_id END""")
            self.reserve(store)
            self.snapshot['plan_id'] = SECOND
            self.reserve(store)
            before = self.rows(store)
            with patch.object(store, '_write', wraps=store._write) as write:
                with self.assertRaises(sqlite3.IntegrityError):
                    store._runtime_recover_all(now=NOW)
                self.assertEqual(write.call_count, 2)
            self.assertFalse(store.db.in_transaction)
            self.assertEqual(self.rows(store), before)
            self.assertEqual(store._runtime_pending(now=NOW), 2)
            for plan in (PLAN, SECOND):
                status = store.status(plan, halted=False)
                self.assertEqual(status['state'], 'RESERVED')
                self.assertEqual(status['attempts_used'], 1)
