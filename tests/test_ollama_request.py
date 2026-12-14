import json
import unittest
from unittest.mock import patch
from nexus_exchange.ollama_request import prepare_generate
from nexus_exchange.advisory_fixture_transcript import FIXTURE_MODEL_SHA256


class RequestBoundaryTests(unittest.TestCase):
    def test_fixed_wire_and_fresh_projection(self):
        request = {'model_sha256': 'a'*64, 'request_sha256': 'b'*64, 'fields': []}
        with patch('nexus_exchange.ollama_request.build_request', return_value=request) as build:
            retained, raw = prepare_generate({}, 'qwen3:4b', 'a'*64, 1,
                                            now=None, approved=True, halted=False)
        self.assertEqual(retained, request)
        build.assert_called_once_with({}, 'a'*64, 1, now=None, approved=True,
                                      halted=False, history_pin=None)
        body = json.loads(raw)
        self.assertEqual(set(body), {'model', 'prompt', 'stream', 'think', 'format', 'options', 'keep_alive'})
        self.assertEqual(body['model'], 'qwen3:4b')
        self.assertIs(body['stream'], False)
        self.assertIs(body['think'], False)
        self.assertEqual(body['format'], 'json')
        self.assertEqual(body['options'], {'temperature': 0, 'num_predict': 2048})
        self.assertEqual(body['keep_alive'], 0)
        self.assertIn('b'*64, body['prompt'])

    def test_unsupported_model_or_pin_rejected(self):
        for model, pin in [('other', 'a'*64), ('qwen3:4b', FIXTURE_MODEL_SHA256)]:
            with self.subTest(model=model), patch('nexus_exchange.ollama_request.build_request') as build:
                with self.assertRaises(ValueError):
                    prepare_generate({}, model, pin, 1, now=None, approved=True, halted=False)
                build.assert_not_called()

    def test_oversized_projection_rejected(self):
        with patch('nexus_exchange.ollama_request.build_request', return_value={'fields': ['x'*100000]}):
            with self.assertRaises(ValueError):
                prepare_generate({}, 'qwen3:14b', 'a'*64, 1, now=None, approved=True, halted=False)


class RequestIntegrationTests(unittest.TestCase):
    def test_exact_real_projection_and_flags(self):
        from test_context_packet import NOW, snapshot
        from nexus_exchange.local_advisory import build_request
        s = snapshot(held=True, reference=True)
        opts = dict(now=NOW, approved=True, halted=False)
        request, raw = prepare_generate(s, 'qwen3:14b', 'd'*64, 1, **opts)
        self.assertEqual(request, build_request(s, 'd'*64, 1, **opts))
        self.assertEqual((request, raw), prepare_generate(s, 'qwen3:14b', 'd'*64, 1, **opts))
        self.assertEqual(json.loads(json.loads(raw)['prompt'].split('\n', 1)[1]), request)
        self.assertEqual(request['source_hold'], 'SOURCE_REVIEW_REQUIRED')
        for flag in ('independently_verified', 'execution_eligible', 'external_authority', 'dispatch_enabled'):
            self.assertIs(request[flag], False)

    def test_real_consent_and_attempt_ceiling(self):
        from test_context_packet import NOW, snapshot
        s = snapshot()
        for approved, halted in [(False, False), (True, True), (True, None), (1, False)]:
            with self.subTest(approved=approved, halted=halted), self.assertRaises(PermissionError):
                prepare_generate(s, 'qwen3:4b', 'd'*64, 1, now=NOW, approved=approved, halted=halted)
        for attempt in (0, 4, True):
            with self.subTest(attempt=attempt), self.assertRaises(ValueError):
                prepare_generate(s, 'qwen3:4b', 'd'*64, attempt, now=NOW, approved=True, halted=False)
