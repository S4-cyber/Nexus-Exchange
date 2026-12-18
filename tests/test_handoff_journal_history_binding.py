"""Owned fixtures for per-attempt historical handoff binding."""
import hashlib
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from nexus_exchange.agent_handoff import NextStep, handoff_sha256, parse_handoff
from nexus_exchange.handoff_journal import initialize, record_review


class HistoryBindingTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = sqlite3.connect(Path(directory.name) / 'history.db')
        self.addCleanup(self.db.close)
        initialize(self.db)
        self.task = parse_handoff(dict(task_id='TASK.history', from_role='Scout',
            to_role='Council', objective='Review fixture', acceptance_criteria=['identity'],
            source_references=['fixture:1'], constraints=['offline only'], attempt=1))

    def review(self, attempt, verdict='FAIL'):
        handoff = replace(self.task, attempt=attempt)
        return record_review(self.db, handoff, verdict=verdict,
            expected_handoff_sha256=handoff_sha256(handoff),
            expected_evidence_sha256={'identity': hashlib.sha256(b'fixture').hexdigest()},
            evidence_artifacts={'identity': b'fixture'})

    def snapshot(self):
        return self.db.execute('SELECT * FROM main.handoff_reviews_v1 ORDER BY attempt').fetchall()

    def replace_digest(self, attempt, digest):
        self.db.execute('UPDATE main.handoff_reviews_v1 SET handoff_sha256=? WHERE attempt=?',
                        (digest, attempt))
        self.db.commit()

    def assert_rejected_unchanged(self, attempt):
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, 'inconsistent review history'):
            self.review(attempt, 'PASS')
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.db.in_transaction)

    def test_unrelated_well_formed_digest_denied(self):
        self.assertEqual(self.review(1), NextStep.RETRY)
        self.replace_digest(1, 'a' * 64)
        self.assert_rejected_unchanged(2)

    def test_digest_from_different_objective_denied(self):
        self.review(1)
        self.replace_digest(1, handoff_sha256(replace(self.task, objective='Other scope')))
        self.assert_rejected_unchanged(2)

    def test_digest_from_wrong_attempt_denied(self):
        self.review(1)
        self.review(2)
        self.replace_digest(2, handoff_sha256(self.task))
        self.assert_rejected_unchanged(3)

    def test_valid_retry_chain_preserves_escalation_and_replay(self):
        self.assertEqual(self.review(1), NextStep.RETRY)
        self.assertEqual(self.review(2), NextStep.RETRY)
        self.assertEqual(self.review(3), NextStep.ESCALATE)
        self.assertEqual(len(self.snapshot()), 3)
        with self.assertRaises(ValueError):
            self.review(3, 'PASS')
