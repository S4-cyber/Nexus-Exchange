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
        self.db.execute("CREATE TRIGGER reject_review BEFORE INSERT ON handoff_reviews_v1 "
                        "BEGIN SELECT RAISE(ABORT, 'fixture failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.review()
        self.assertFalse(self.db.in_transaction)
        self.db.execute('DROP TRIGGER reject_review')
        self.assertEqual(self.review(), NextStep.ADVANCE)

    def test_only_digest_metadata_retained(self):
        self.review()
        row = self.db.execute('SELECT * FROM handoff_reviews_v1').fetchone()
        self.assertEqual(row[:2], ('TASK.1', 1))
        self.assertEqual(row[-1], 'ADVANCE')
        for digest in row[2:-1]:
            self.assertRegex(digest, r'^[0-9a-f]{64}$')
