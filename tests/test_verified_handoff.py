"""Owned fixture checks for criterion-specific evidence admission."""
import hashlib
import unittest
from dataclasses import replace

from nexus_exchange import agent_handoff as h


def fixture(attempt=1):
    return h.parse_handoff(dict(task_id='TASK.1', from_role='Scout', to_role='Council',
        objective='Review fixture', acceptance_criteria=['identity', 'provenance'],
        source_references=['fixture:1'], constraints=['offline only'], attempt=attempt))


class VerifiedHandoffTests(unittest.TestCase):
    def setUp(self):
        self.task = fixture()
        self.artifacts = {'identity': b'identity fixture', 'provenance': b'provenance fixture'}
        self.pins = {k: hashlib.sha256(v).hexdigest() for k, v in self.artifacts.items()}

    def review(self, **changes):
        args = dict(handoff=self.task, verdict='PASS',
                    expected_handoff_sha256=h.handoff_sha256(self.task),
                    expected_evidence_sha256=self.pins, evidence_artifacts=self.artifacts)
        return h.review_verified_handoff(**(args | changes))

    def test_exact_evidence_advances_only_workflow(self):
        self.assertEqual(self.review(), h.NextStep.ADVANCE)
        self.assertFalse(h.action_authorized_by_handoff('send_email'))

    def test_missing_or_changed_evidence_does_not_advance(self):
        for artifacts in ({}, {'identity': self.artifacts['identity']},
                          self.artifacts | {'provenance': b'changed'}):
            with self.subTest(artifacts=artifacts):
                self.assertEqual(self.review(evidence_artifacts=artifacts), h.NextStep.NEEDS_EVIDENCE)

    def test_swapped_criteria_do_not_advance(self):
        self.assertEqual(self.review(evidence_artifacts={'identity': self.artifacts['provenance'],
            'provenance': self.artifacts['identity']}), h.NextStep.NEEDS_EVIDENCE)

    def test_old_scope_cannot_advance_new_scope(self):
        for task in (fixture(2), replace(self.task, objective='Other objective'),
                     replace(self.task, constraints=('different constraint',))):
            with self.subTest(task=task):
                self.assertEqual(self.review(handoff=task), h.NextStep.NEEDS_EVIDENCE)

    def test_final_attempt_missing_or_failed_escalates(self):
        self.task = fixture(3)
        self.assertEqual(self.review(evidence_artifacts={}), h.NextStep.ESCALATE)
        self.assertEqual(self.review(verdict='FAIL'), h.NextStep.ESCALATE)
        self.assertEqual(self.review(), h.NextStep.ADVANCE)

    def test_failure_cannot_be_overridden_by_matching_artifacts(self):
        self.assertEqual(self.review(verdict='FAIL'), h.NextStep.RETRY)

    def test_malformed_or_unbounded_inputs_rejected(self):
        for changes in ({'expected_handoff_sha256': 'x'},
                        {'expected_evidence_sha256': {}},
                        {'expected_evidence_sha256': self.pins | {'extra': 'a'*64}},
                        {'expected_evidence_sha256': self.pins | {'identity': 'A'*64}},
                        {'evidence_artifacts': self.artifacts | {'extra': b'x'}},
                        {'evidence_artifacts': self.artifacts | {'identity': bytearray(b'x')}},
                        {'evidence_artifacts': self.artifacts | {'identity': b'x'*(1048576+1)}},
                        {'evidence_artifacts': self.artifacts | {'identity': b''}},
                        {'verdict': 'APPROVE'}):
            with self.subTest(keys=tuple(changes)), self.assertRaises(ValueError):
                self.review(**changes)

    def test_scope_hash_is_deterministic_and_validated(self):
        self.assertEqual(h.handoff_sha256(self.task), h.handoff_sha256(fixture()))
        self.assertNotEqual(h.handoff_sha256(self.task), h.handoff_sha256(fixture(2)))
        with self.assertRaises(ValueError):
            h.handoff_sha256(replace(self.task, attempt=True))
