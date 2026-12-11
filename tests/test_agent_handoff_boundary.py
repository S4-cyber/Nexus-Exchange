import hashlib
import json
import unittest
from dataclasses import replace

from nexus_exchange.agent_handoff import (
    NextStep, handoff_sha256, parse_handoff, review_handoff,
    review_verified_handoff,
)


def sample():
    return dict(task_id='TASK.13', from_role='Scout', to_role='Council',
                objective='Review candidate', acceptance_criteria=['identity', 'source'],
                source_references=['sha256:fixture'], constraints=['no external actions'],
                attempt=1)


class HandoffBoundaryTests(unittest.TestCase):
    def test_direct_instance_does_not_copy_unvalidated_values(self):
        calls = []

        class Unexpected:
            def __deepcopy__(self, memo):
                calls.append('copy')
                return 'replacement'

        good = parse_handoff(sample())
        invalids = (replace(good, objective=Unexpected()),
                    replace(good, acceptance_criteria=(Unexpected(),)))
        for invalid in invalids:
            for operation in (handoff_sha256,
                              lambda h: review_handoff(h, verdict='PASS', evidence=['a', 'b']),
                              lambda h: review_verified_handoff(
                                  h, verdict='FAIL', expected_handoff_sha256='0' * 64,
                                  expected_evidence_sha256={}, evidence_artifacts={})):
                with self.subTest(operation=operation, invalid=type(invalid.objective)):
                    with self.assertRaises(ValueError):
                        operation(invalid)
        self.assertEqual(calls, [])

    def test_cyclic_and_oversized_sequence_rejected_before_copy(self):
        good = parse_handoff(sample())
        cycle = []
        cycle.append(cycle)
        for invalid in (replace(good, constraints=cycle),
                        replace(good, acceptance_criteria=['x'] * 17)):
            with self.assertRaises(ValueError):
                handoff_sha256(invalid)

    def test_valid_digest_and_verified_review_unchanged(self):
        raw = sample()
        handoff = parse_handoff(raw)
        expected = hashlib.sha256(b'nexus-handoff-v1\0' + json.dumps(
            raw, sort_keys=True, ensure_ascii=True, separators=(',', ':')).encode('ascii')).hexdigest()
        self.assertEqual(handoff_sha256(handoff), expected)
        artifacts = {'identity': b'identity fixture', 'source': b'source fixture'}
        pins = {k: hashlib.sha256(v).hexdigest() for k, v in artifacts.items()}
        self.assertEqual(review_verified_handoff(
            handoff, verdict='PASS', expected_handoff_sha256=expected,
            expected_evidence_sha256=pins, evidence_artifacts=artifacts), NextStep.ADVANCE)
        final = replace(handoff, attempt=3)
        self.assertEqual(review_verified_handoff(
            final, verdict='PASS', expected_handoff_sha256=handoff_sha256(final),
            expected_evidence_sha256=pins, evidence_artifacts={}), NextStep.ESCALATE)
