"""Owned corruption fixtures for bounded historical journal text reads."""
import hashlib
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from nexus_exchange.agent_handoff import NextStep, handoff_sha256, parse_handoff
from nexus_exchange.handoff_journal import initialize, record_review


class StorageTextTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)
        self.task = parse_handoff(dict(task_id='TASK.storage', from_role='Scout',
            to_role='Council', objective='Review fixture', acceptance_criteria=['identity'],
            source_references=['fixture:1'], constraints=['offline only'], attempt=1))

    def open_db(self, name, encoding='UTF-8'):
        db = sqlite3.connect(self.path / name)
        self.addCleanup(db.close)
        db.execute(f"PRAGMA encoding='{encoding}'")
        initialize(db)
        return db

    def review(self, db, attempt, verdict='FAIL'):
        handoff = replace(self.task, attempt=attempt)
        return record_review(db, handoff, verdict=verdict,
            expected_handoff_sha256=handoff_sha256(handoff),
            expected_evidence_sha256={'identity': hashlib.sha256(b'fixture').hexdigest()},
            evidence_artifacts={'identity': b'fixture'})

    def snapshot(self, db):
        return db.execute('SELECT hex(task_id), hex(attempt), hex(scope_sha256), '
            'hex(handoff_sha256), hex(review_sha256), hex(next_step) '
            'FROM main.handoff_reviews_v1 ORDER BY rowid').fetchall()

    def assert_rejected_unchanged(self, db):
        before = self.snapshot(db)
        with self.assertRaisesRegex(ValueError, 'inconsistent review history'):
            self.review(db, 2, 'PASS')
        self.assertEqual(self.snapshot(db), before)
        self.assertFalse(db.in_transaction)

    def test_malformed_utf8_in_each_historical_field(self):
        for column in ('scope_sha256', 'handoff_sha256', 'review_sha256', 'next_step', 'attempt'):
            with self.subTest(column=column):
                db = self.open_db(column + '.db')
                self.review(db, 1)
                db.execute('PRAGMA ignore_check_constraints=ON')
                db.execute(f"UPDATE main.handoff_reviews_v1 SET {column}=CAST(X'FF' AS TEXT)")
                db.commit()
                db.execute('PRAGMA ignore_check_constraints=OFF')
                self.assert_rejected_unchanged(db)

    def test_oversized_text_and_embedded_nul(self):
        for index, value in enumerate(('a' * 1048576, 'a' * 64 + '\0')):
            with self.subTest(index=index):
                db = self.open_db(f'oversize-{index}.db')
                self.review(db, 1)
                db.execute('UPDATE main.handoff_reviews_v1 SET review_sha256=?', (value,))
                db.commit()
                self.assert_rejected_unchanged(db)

    def test_blob_not_accepted_as_text(self):
        db = self.open_db('blob.db')
        self.review(db, 1)
        db.execute('UPDATE main.handoff_reviews_v1 SET review_sha256=CAST(review_sha256 AS BLOB)')
        db.commit()
        self.assert_rejected_unchanged(db)

    def test_valid_retry_history_all_database_encodings(self):
        for encoding in ('UTF-8', 'UTF-16le', 'UTF-16be'):
            with self.subTest(encoding=encoding):
                db = self.open_db(encoding + '.db', encoding)
                self.assertEqual(db.execute('PRAGMA encoding').fetchone(), (encoding,))
                self.assertEqual(self.review(db, 1), NextStep.RETRY)
                self.assertEqual(self.review(db, 2), NextStep.RETRY)
                self.assertEqual(self.review(db, 3), NextStep.ESCALATE)
                self.assertEqual(len(self.snapshot(db)), 3)
