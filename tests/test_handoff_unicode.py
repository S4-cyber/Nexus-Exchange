"""Reject non-scalar Unicode at the canonical handoff boundary."""
import hashlib
import unittest
from dataclasses import replace

from nexus_exchange.agent_handoff import (NextStep, handoff_sha256, parse_handoff,
    review_handoff, review_verified_handoff)


def proposal():
    return dict(task_id='TASK.unicode', from_role='Scout', to_role='Council',
        objective='Review \U0001f680', acceptance_criteria=['identity'],
        source_references=['fixture:1'], constraints=['offline only'], attempt=1)


class HandoffUnicodeTests(unittest.TestCase):
    def test_surrogate_pair_cannot_alias_valid_scalar_digest(self):
        valid = parse_handoff(proposal())
        invalid = replace(valid, objective='Review \ud83d\ude80')
        with self.assertRaises(ValueError):
            handoff_sha256(invalid)
        with self.assertRaises(ValueError):
            review_verified_handoff(invalid, verdict='PASS',
                expected_handoff_sha256=handoff_sha256(valid),
                expected_evidence_sha256={'identity': hashlib.sha256(b'fixture').hexdigest()},
                evidence_artifacts={'identity': b'fixture'})

    def test_surrogates_rejected_in_every_free_text_field(self):
        for field in ('from_role', 'to_role', 'objective', 'acceptance_criteria',
                      'source_references', 'constraints'):
            for invalid in ('\ud800', '\udfff', '\ud83d\ude80'):
                with self.subTest(field=field, invalid=ascii(invalid)):
                    raw = proposal()
                    raw[field] = [invalid] if isinstance(raw[field], list) else invalid
                    with self.assertRaises(ValueError):
                        parse_handoff(raw)

    def test_unverified_evidence_references_reject_surrogates(self):
        with self.assertRaises(ValueError):
            review_handoff(parse_handoff(proposal()), verdict='PASS', evidence=['\ud800'])

    def test_valid_astral_scalar_digest_and_verification_unchanged(self):
        valid = parse_handoff(proposal())
        self.assertEqual(handoff_sha256(valid), 'b507f4b0d170befce3f7acf26fa24e043e7fd9dc4916e03cca675d09f74d40ae')
        self.assertEqual(review_verified_handoff(valid, verdict='PASS',
            expected_handoff_sha256=handoff_sha256(valid),
            expected_evidence_sha256={'identity': hashlib.sha256(b'fixture').hexdigest()},
            evidence_artifacts={'identity': b'fixture'}), NextStep.ADVANCE)
