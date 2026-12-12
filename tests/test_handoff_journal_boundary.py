import hashlib
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from nexus_exchange.agent_handoff import NextStep, handoff_sha256, parse_handoff
from nexus_exchange.handoff_journal import initialize, record_review


class JournalBoundaryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = sqlite3.connect(Path(temp.name) / 'journal.db')
        self.addCleanup(self.db.close)
        initialize(self.db)
        self.task = parse_handoff(dict(task_id='TASK.1', from_role='Scout', to_role='Council',
            objective='Review fixture', acceptance_criteria=['identity'],
            source_references=['fixture:1'], constraints=['offline only'], attempt=1))
        self.args = dict(verdict='PASS', expected_handoff_sha256=handoff_sha256(self.task),
                         expected_evidence_sha256={'identity': hashlib.sha256(b'fixture').hexdigest()},
                         evidence_artifacts={'identity': b'fixture'})

    def assert_empty(self):
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.db.execute('SELECT count(*) FROM main.handoff_reviews_v1').fetchone(), (0,))

    def test_copy_hook_cannot_substitute_valid_fields(self):
        calls = []

        class Unexpected:
            def __deepcopy__(self, memo):
                calls.append('copy')
                return 'Review fixture'

        with self.assertRaises(ValueError):
            record_review(self.db, replace(self.task, objective=Unexpected()), **self.args)
        self.assertEqual(calls, [])
        self.assert_empty()
        self.assertEqual(record_review(self.db, self.task, **self.args), NextStep.ADVANCE)

    def test_nested_copy_hook_rejected_without_invocation(self):
        calls = []

        class Unexpected:
            def __deepcopy__(self, memo):
                calls.append('copy')
                return 'identity'

        with self.assertRaises(ValueError):
            record_review(self.db, replace(self.task, acceptance_criteria=(Unexpected(),)), **self.args)
        self.assertEqual(calls, [])
        self.assert_empty()

    def test_cycle_rejected_without_consuming_attempt(self):
        cycle = []
        cycle.append(cycle)
        with self.assertRaises(ValueError):
            record_review(self.db, replace(self.task, constraints=cycle), **self.args)
        self.assert_empty()
        self.assertEqual(record_review(self.db, self.task, **self.args), NextStep.ADVANCE)
        with self.assertRaises(ValueError):
            record_review(self.db, self.task, **self.args)
