"""Owned SQLite fixtures: corrupted task identity must not reset retry limits."""
import hashlib
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from nexus_exchange.agent_handoff import NextStep, handoff_sha256, parse_handoff
from nexus_exchange.handoff_journal import initialize, record_review


class JournalIdentityTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)
        self.task = parse_handoff(dict(task_id='TASK.identity', from_role='Scout',
            to_role='Council', objective='Review fixture', acceptance_criteria=['identity'],
            source_references=['fixture:1'], constraints=['offline only'], attempt=1))

    def open_db(self, name, encoding='UTF-8'):
        db = sqlite3.connect(self.path / name)
        self.addCleanup(db.close)
        db.execute(f"PRAGMA encoding='{encoding}'")
        initialize(db)
        return db

    def review(self, db, attempt, verdict='FAIL', task=None):
        handoff = replace(task or self.task, attempt=attempt)
        return record_review(db, handoff, verdict=verdict,
            expected_handoff_sha256=handoff_sha256(handoff),
            expected_evidence_sha256={'identity': hashlib.sha256(b'fixture').hexdigest()},
            evidence_artifacts={'identity': b'fixture'})

    def snapshot(self, db):
        return db.execute('SELECT typeof(task_id), hex(task_id), attempt, scope_sha256, '
            'handoff_sha256, review_sha256, next_step FROM main.handoff_reviews_v1 '
            'ORDER BY rowid').fetchall()

    def assert_rejected_unchanged(self, db, attempt):
        before = self.snapshot(db)
        with self.assertRaisesRegex(ValueError, 'task identity'):
            self.review(db, attempt, 'PASS')
        self.assertEqual(self.snapshot(db), before)
        self.assertFalse(db.in_transaction)

    def test_blob_only_terminal_identity_cannot_restart(self):
        for encoding in ('UTF-8', 'UTF-16le', 'UTF-16be'):
            with self.subTest(encoding=encoding):
                db = self.open_db(encoding + '.db', encoding)
                self.assertEqual(self.review(db, 1, 'PASS'), NextStep.ADVANCE)
                db.execute('UPDATE main.handoff_reviews_v1 SET task_id=CAST(task_id AS BLOB)')
                db.commit()
                self.assert_rejected_unchanged(db, 1)

    def test_mixed_identity_cannot_hide_consumed_attempt(self):
        db = self.open_db('mixed.db')
        self.review(db, 1)
        self.review(db, 2)
        db.execute('UPDATE main.handoff_reviews_v1 SET task_id=CAST(task_id AS BLOB) WHERE attempt=2')
        db.commit()
        self.assert_rejected_unchanged(db, 2)

    def test_ascii_blob_alias_in_utf16_database(self):
        db = self.open_db('ascii.db', 'UTF-16le')
        self.review(db, 1)
        db.execute('UPDATE main.handoff_reviews_v1 SET task_id=?', (self.task.task_id.encode('ascii'),))
        db.commit()
        self.assert_rejected_unchanged(db, 1)

    def test_unrelated_blob_does_not_block_exact_valid_task(self):
        db = self.open_db('unrelated.db')
        self.review(db, 1, task=replace(self.task, task_id='TASK.other'))
        db.execute('UPDATE main.handoff_reviews_v1 SET task_id=CAST(task_id AS BLOB)')
        db.commit()
        self.assertEqual(self.review(db, 1), NextStep.RETRY)
        self.assertEqual(self.review(db, 2), NextStep.RETRY)
        self.assertEqual(self.review(db, 3), NextStep.ESCALATE)
        with self.assertRaises(ValueError):
            self.review(db, 1, 'PASS')
