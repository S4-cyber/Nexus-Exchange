import hashlib
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Barrier

from nexus_exchange.agent_handoff import NextStep, handoff_sha256, parse_handoff


def task(attempt=1):
    return parse_handoff(dict(task_id='TASK.1', from_role='Scout', to_role='Council',
        objective='Review fixture', acceptance_criteria=['identity'],
        source_references=['fixture:1'], constraints=['offline only'], attempt=attempt))


class HandoffJournalTests(unittest.TestCase):
    def setUp(self):
        from nexus_exchange import handoff_journal
        self.journal = handoff_journal
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'journal.db'
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.journal.initialize(self.db)

    def review(self, handoff=None, db=None, **changes):
        handoff = handoff or task()
        args = dict(verdict='PASS', expected_handoff_sha256=handoff_sha256(handoff),
                    expected_evidence_sha256={'identity': hashlib.sha256(b'fixture').hexdigest()},
                    evidence_artifacts={'identity': b'fixture'})
        return self.journal.record_review(db or self.db, handoff, **(args | changes))

    def test_advance_is_terminal_and_replay_rejected_after_reopen(self):
        self.assertEqual(self.review(), NextStep.ADVANCE)
        self.db.close()
        reopened = sqlite3.connect(self.path)
        try:
            with self.assertRaises(ValueError):
                self.review(db=reopened)
            with self.assertRaises(ValueError):
                self.review(task(2), db=reopened)
        finally:
            reopened.close()

    def test_three_attempt_ceiling(self):
        self.assertEqual(self.review(verdict='FAIL'), NextStep.RETRY)
        self.assertEqual(self.review(task(2), evidence_artifacts={}), NextStep.NEEDS_EVIDENCE)
        self.assertEqual(self.review(task(3), verdict='FAIL'), NextStep.ESCALATE)
        with self.assertRaises(ValueError):
            self.review(task(3))
        self.assertEqual(self.db.execute('SELECT count(*) FROM handoff_reviews_v1').fetchone()[0], 3)

    def test_no_skipped_attempt_or_scope_change(self):
        with self.assertRaises(ValueError):
            self.review(task(2))
        self.review(verdict='FAIL')
        for changed in (task(3), replace(task(2), objective='Different scope')):
            with self.assertRaises(ValueError):
                self.review(changed)
        self.assertEqual(self.review(task(2)), NextStep.ADVANCE)

    def test_bad_review_does_not_consume_attempt(self):
        with self.assertRaises(ValueError):
            self.review(expected_evidence_sha256={})
        self.assertEqual(self.review(), NextStep.ADVANCE)

    def test_existing_transaction_is_not_committed_or_rolled_back(self):
        self.db.execute('BEGIN')
        with self.assertRaises(ValueError):
            self.review()
        self.assertTrue(self.db.in_transaction)
        self.db.rollback()
        self.assertEqual(self.review(), NextStep.ADVANCE)

    def test_two_connections_only_one_can_advance(self):
        barrier = Barrier(2, timeout=5)
        def run():
            db = sqlite3.connect(self.path, timeout=5)
            try:
                barrier.wait()
                try:
                    return self.review(db=db)
                except ValueError:
                    return 'rejected'
            finally:
                db.close()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [pool.submit(run) for _ in range(2)]
            self.assertCountEqual([f.result(timeout=10) for f in results],
                                  [NextStep.ADVANCE, 'rejected'])

    def test_storage_failure_rolls_back_and_recovers(self):
        denied = []

        def authorize(action, arg1, arg2, database, source):
            if action == sqlite3.SQLITE_INSERT and arg1 == 'handoff_reviews_v1':
                denied.append(action)
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        self.db.set_authorizer(authorize)
        with self.assertRaises(sqlite3.DatabaseError):
            self.review()
        self.assertTrue(denied)
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.db.execute('SELECT count(*) FROM handoff_reviews_v1').fetchone(), (0,))
        # The owned fixture uses a fresh connection for recovery: disabling an
        # authorizer with None is supported only starting in Python 3.11.
        self.db.close()
        reopened = sqlite3.connect(self.path)
        try:
            self.assertEqual(self.review(db=reopened), NextStep.ADVANCE)
            self.assertEqual(reopened.execute('SELECT count(*) FROM handoff_reviews_v1').fetchone(), (1,))
        finally:
            reopened.close()

    def test_only_digest_metadata_retained(self):
        self.review()
        row = self.db.execute('SELECT * FROM handoff_reviews_v1').fetchone()
        self.assertEqual(row[:2], ('TASK.1', 1))
        self.assertEqual(row[-1], 'ADVANCE')
        for digest in row[2:-1]:
            self.assertRegex(digest, r'^[0-9a-f]{64}$')

    def test_temp_shadow_cannot_reset_terminal_attempt(self):
        self.assertEqual(self.review(), NextStep.ADVANCE)
        self.db.execute('CREATE TEMP TABLE handoff_reviews_v1 AS SELECT * FROM main.handoff_reviews_v1 WHERE 0')
        with self.assertRaises(ValueError):
            self.review()
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.db.execute('SELECT count(*) FROM main.handoff_reviews_v1').fetchone(), (1,))

    def test_ignored_insert_cannot_report_advance(self):
        self.db.execute('CREATE TRIGGER ignore_review BEFORE INSERT ON handoff_reviews_v1 '
                        'BEGIN SELECT RAISE(IGNORE); END')
        with self.assertRaises(ValueError):
            self.review()
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.db.execute('SELECT count(*) FROM handoff_reviews_v1').fetchone(), (0,))

    def test_unsafe_disk_durability_denies_without_changing_settings(self):
        self.db.execute('PRAGMA synchronous=OFF')
        with self.assertRaises(PermissionError):
            self.review()
        self.assertEqual(self.db.execute('PRAGMA synchronous').fetchone(), (0,))
        self.assertFalse(self.db.in_transaction)
        self.db.execute('PRAGMA synchronous=FULL')
        self.assertEqual(self.review(), NextStep.ADVANCE)

    def test_canonical_council_namespace_is_reserved(self):
        with self.assertRaises(ValueError):
            self.review(replace(task(), task_id='COUNCIL.' + 'a'*64))
        self.assertEqual(self.db.execute('SELECT count(*) FROM handoff_reviews_v1').fetchone(), (0,))

    def test_foreign_key_relationship_denies_review(self):
        self.db.execute('CREATE TABLE linked (task_id TEXT, attempt INTEGER, '
                        'FOREIGN KEY(task_id, attempt) REFERENCES handoff_reviews_v1(task_id, attempt))')
        with self.assertRaises(ValueError):
            self.review()
        self.assertFalse(self.db.in_transaction)
