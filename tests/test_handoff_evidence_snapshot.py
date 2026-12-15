"""Evidence verification must use the same bounded values it admitted."""
import hashlib
import unittest
from unittest.mock import patch

from nexus_exchange import agent_handoff as handoff


class EvidenceSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.task = handoff.parse_handoff(dict(
            task_id='snapshot.1', from_role='Scout', to_role='Council',
            objective='Review owned fixture', acceptance_criteria=['source'],
            source_references=['fixture'], constraints=['offline'], attempt=1))
        self.digest = handoff.handoff_sha256(self.task)
        self.good = b'owned evidence'
        self.bad = b'other evidence'
        self.pins = {'source': hashlib.sha256(self.good).hexdigest()}
        self.artifacts = {'source': self.good}

    def review(self):
        return handoff.review_verified_handoff(self.task, verdict='PASS',
            expected_handoff_sha256=self.digest,
            expected_evidence_sha256=self.pins, evidence_artifacts=self.artifacts)

    def during_digest(self, change):
        original = handoff.handoff_sha256

        def digest(task):
            change()
            return original(task)

        with patch.object(handoff, 'handoff_sha256', side_effect=digest):
            return self.review()

    def test_substituted_artifact_does_not_repair_failed_evidence(self):
        self.artifacts['source'] = self.bad
        self.assertIs(self.during_digest(lambda: self.artifacts.update(source=self.good)),
                      handoff.NextStep.NEEDS_EVIDENCE)

    def test_substituted_pin_does_not_repair_failed_evidence(self):
        self.pins['source'] = hashlib.sha256(self.bad).hexdigest()
        self.assertIs(self.during_digest(lambda: self.pins.update(
            source=hashlib.sha256(self.good).hexdigest())), handoff.NextStep.NEEDS_EVIDENCE)

    def test_cleared_pins_do_not_raise_during_digest(self):
        self.assertIs(self.during_digest(self.pins.clear), handoff.NextStep.ADVANCE)

    def test_valid_snapshot_and_final_attempt(self):
        self.assertIs(self.review(), handoff.NextStep.ADVANCE)
        from dataclasses import replace
        self.task = replace(self.task, attempt=3)
        self.digest = handoff.handoff_sha256(self.task)
        self.artifacts['source'] = self.bad
        self.assertIs(self.review(), handoff.NextStep.ESCALATE)
        self.assertFalse(handoff.action_authorized_by_handoff('payment'))
