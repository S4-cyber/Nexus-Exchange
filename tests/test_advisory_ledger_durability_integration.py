"""Store-level durability admission; owned synthetic Council fixtures only."""
import unittest
from unittest.mock import patch

import test_advisory_attempts as fixtures
from test_advisory_attempts import NOW, PLAN
from nexus_exchange.advisory_attempts import AdvisoryAttemptStore


class LedgerDurabilityIntegrationTests(unittest.TestCase):
    setUp = fixtures.AdvisoryAttemptTests.setUp
    reserve = fixtures.AdvisoryAttemptTests.reserve
    fail = fixtures.AdvisoryAttemptTests.fail

    def test_unsafe_disk_journals_do_not_consume_a_reservation(self):
        with AdvisoryAttemptStore(self.path) as store:
            for mode in ('MEMORY', 'OFF'):
                with self.subTest(mode=mode):
                    store.db.execute('PRAGMA main.journal_mode=' + mode)
                    with patch.object(store, '_write', wraps=store._write) as write:
                        with self.assertRaisesRegex(PermissionError, 'unsafe advisory ledger durability'):
                            self.reserve(store)
                        write.assert_not_called()
                    self.assertFalse(store.db.in_transaction)
                    self.assertEqual(store.preview_budget(PLAN, halted=False),
                                     dict(state='NOT_STARTED', attempts_used=0, next_attempt=1))
            store.db.execute('PRAGMA main.journal_mode=DELETE')
            self.assertEqual(self.reserve(store)['ticket']['attempt'], 1)

    def test_weak_sync_blocks_failure_and_recovery_without_losing_history(self):
        query = 'SELECT plan_id,payload,digest FROM main.advisory_attempts_v1'
        with AdvisoryAttemptStore(self.path) as store:
            reservation = self.reserve(store)
            before = store.db.execute(query).fetchall()
            for mode in ('OFF', 'NORMAL'):
                with self.subTest(mode=mode):
                    store.db.execute('PRAGMA main.synchronous=' + mode)
                    with patch.object(store, '_write', wraps=store._write) as write:
                        with self.assertRaisesRegex(PermissionError, 'unsafe advisory ledger durability'):
                            self.fail(store, reservation['ticket'])
                        with self.assertRaisesRegex(PermissionError, 'unsafe advisory ledger durability'):
                            store._runtime_recover_all(now=NOW)
                        write.assert_not_called()
                    self.assertFalse(store.db.in_transaction)
                    self.assertEqual(store.db.execute(query).fetchall(), before)
                    self.assertEqual(store._runtime_pending(now=NOW), 1)
            store.db.execute('PRAGMA main.synchronous=FULL')
            self.assertEqual(store._runtime_recover_all(now=NOW), dict(recovered=1, escalated=0))
            self.assertEqual(self.reserve(store)['ticket']['attempt'], 2)

    def test_persistent_wal_reservation_survives_reopen(self):
        with AdvisoryAttemptStore(self.path) as store:
            self.assertEqual(store.db.execute('PRAGMA main.journal_mode=WAL').fetchone(), ('wal',))
            reservation = self.reserve(store)
        with AdvisoryAttemptStore(self.path, existing_only=True) as store:
            self.assertEqual(store.status(PLAN, halted=False)['state'], 'RESERVED')
            self.fail(store, reservation['ticket'])
            self.assertEqual(self.reserve(store)['ticket']['attempt'], 2)
