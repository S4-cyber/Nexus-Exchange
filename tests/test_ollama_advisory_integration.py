import json
import unittest
from datetime import timedelta

from nexus_exchange.advisory_fixture_transcript import FIXTURE_MODEL_SHA256
from nexus_exchange.local_advisory import build_request, TTL
from nexus_exchange.ollama_advisory_wire import review_captured_advice
from test_context_packet import NOW, snapshot
from test_local_advisory_integration import MODEL, wire


def captured(inner, **changes):
    data = dict(model='qwen3:14b', done=True, done_reason='stop',
                response=inner.decode('ascii'))
    data.update(changes)
    return json.dumps(data).encode('utf-8')


def inventory(pin=MODEL):
    return json.dumps({'models': [{'name': 'qwen3:14b', 'model': 'qwen3:14b',
                                    'digest': pin}]}).encode('utf-8')


class OllamaAdvisoryIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.s = snapshot(held=True, reference=True)
        self.request = build_request(self.s, MODEL, 1, now=NOW,
                                     approved=True, halted=False)
        field = self.request['fields'][0]
        self.advice = [dict(field=field['field'], reason=field['state'],
                            reference_id=field['reference_ids'][0])]
        self.raw = captured(wire(self.request, self.advice))

    def review(self, raw=None, request=None, snap=None, **changes):
        opts = dict(expected_model='qwen3:14b', expected_model_sha256=MODEL,
                    inventory_before=inventory(), inventory_after=inventory(),
                    now=NOW, approved=True, halted=False)
        opts.update(changes)
        return review_captured_advice(self.raw if raw is None else raw,
                                      self.request if request is None else request,
                                      self.s if snap is None else snap, **opts)

    def test_real_snapshot_review_preserves_holds_and_no_authority(self):
        result = self.review()
        self.assertEqual(result['advice'], self.advice)
        self.assertEqual(result['source_hold'], 'SOURCE_REVIEW_REQUIRED')
        for flag in ('independently_verified', 'execution_eligible',
                     'external_authority', 'dispatch_enabled'):
            self.assertIs(result[flag], False)

    def test_inner_scope_and_freshness_still_enforced(self):
        altered = [dict(self.advice[0], reference_id='0'*64)]
        for raw in (captured(wire(self.request, altered)), captured(b'{}'),
                    captured(wire(self.request, self.advice), model='qwen3:4b')):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.review(raw=raw)
        with self.assertRaises(ValueError):
            self.review(snap=snapshot())
        with self.assertRaises(ValueError):
            self.review(now=NOW+TTL+timedelta(microseconds=1))

    def test_consent_and_pinned_model_boundary(self):
        for opts in (dict(approved=False), dict(approved=1), dict(halted=True),
                     dict(halted=None), dict(halted=0)):
            with self.subTest(opts=opts), self.assertRaises(PermissionError):
                self.review(raw=b'invalid', **opts)
        for pin in ('e'*64, '0'*64, FIXTURE_MODEL_SHA256, None):
            with self.subTest(pin=pin), self.assertRaises(ValueError):
                self.review(expected_model_sha256=pin)
        fixture = build_request(self.s, FIXTURE_MODEL_SHA256, 1, now=NOW,
                                approved=True, halted=False)
        with self.assertRaises(ValueError):
            self.review(request=fixture, raw=captured(wire(fixture, self.advice)),
                        expected_model_sha256=FIXTURE_MODEL_SHA256,
                        inventory_before=inventory(FIXTURE_MODEL_SHA256),
                        inventory_after=inventory(FIXTURE_MODEL_SHA256))

    def test_both_inventory_observations_must_match_owner_pin(self):
        for opts in (dict(inventory_before=inventory('e'*64)),
                     dict(inventory_after=inventory('e'*64)),
                     dict(inventory_after=b'invalid')):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                self.review(**opts)
