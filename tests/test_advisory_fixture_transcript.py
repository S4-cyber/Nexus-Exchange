import json
import unittest

from nexus_exchange.advisory_fixture_transcript import (
    FIXTURE_MODEL_SHA256, verify_fixed_fixture_transcript,
)


def fixture_request():
    return dict(model_sha256=FIXTURE_MODEL_SHA256, request_sha256='a'*64, fields=[
        dict(field='cost', state='MISSING_REFERENCE', reference_ids=[]),
        dict(field='price', state='REFERENCES_REQUIRE_VERIFICATION', reference_ids=['b'*64, 'c'*64]),
    ])


def wire(request, advice, *, canonical=True):
    payload = dict(format='nexus-local-advice-response-v1', model_sha256=request['model_sha256'],
                   request_sha256=request['request_sha256'], advice=advice)
    return json.dumps(payload, ensure_ascii=True, sort_keys=canonical,
                      separators=(',', ':') if canonical else None, allow_nan=False).encode('ascii')


def advice_rows():
    return [dict(field='cost', reason='MISSING_REFERENCE', reference_id=None),
            dict(field='price', reason='REFERENCES_REQUIRE_VERIFICATION', reference_id='b'*64)]


class FixtureTranscriptTests(unittest.TestCase):
    def test_exact_transcript(self):
        request = fixture_request()
        verify_fixed_fixture_transcript(wire(request, advice_rows()), request)

    def test_subset_and_reordered_rows_rejected(self):
        request = fixture_request()
        for advice in ([], advice_rows()[:1], list(reversed(advice_rows()))):
            with self.subTest(advice=advice), self.assertRaises(ValueError):
                verify_fixed_fixture_transcript(wire(request, advice), request)

    def test_alternate_valid_reference_rejected(self):
        request = fixture_request()
        advice = advice_rows()
        advice[1]['reference_id'] = 'c'*64
        with self.assertRaises(ValueError):
            verify_fixed_fixture_transcript(wire(request, advice), request)

    def test_noncanonical_or_nonbytes_rejected(self):
        request = fixture_request()
        for raw in (wire(request, advice_rows(), canonical=False), bytearray(wire(request, advice_rows()))):
            with self.assertRaises(ValueError):
                verify_fixed_fixture_transcript(raw, request)

    def test_other_model_contract_unchanged(self):
        request = dict(fixture_request(), model_sha256='d'*64)
        verify_fixed_fixture_transcript(wire(request, []), request)
