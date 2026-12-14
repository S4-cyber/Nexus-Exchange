import json
import unittest

from nexus_exchange.ollama_advisory_wire import (
    MAX_WIRE_BYTES, require_inventory_pin, extract_completion,
)

MODEL = 'qwen3:14b'
PIN = 'a' * 64


def wire(value):
    return json.dumps(value).encode('utf-8')


def entry(**changes):
    return dict(dict(name=MODEL, model=MODEL, digest=PIN, size=9300000000), **changes)


def completion(**changes):
    return dict(dict(model=MODEL, done=True, done_reason='stop',
                     response='{"advice":[]}', eval_count=10), **changes)


class OllamaWireTests(unittest.TestCase):
    def test_exact_inventory_pin(self):
        self.assertEqual(require_inventory_pin(wire({'models': [entry()]}), MODEL, PIN), PIN)
        other = entry(name='qwen3:4b', model='qwen3:4b', digest='b' * 64)
        self.assertEqual(require_inventory_pin(wire({'models': [other, entry()]}), MODEL, PIN), PIN)

    def test_inventory_missing_or_changed(self):
        for rows in ([], [entry(digest='b'*64)], [entry(digest=PIN[:12])],
                     [entry(name='qwen3:4b')], [entry(model='qwen3:4b')],
                     [entry(), entry()]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                require_inventory_pin(wire({'models': rows}), MODEL, PIN)

    def test_inventory_invalid_expected(self):
        for model, pin in [('qwen3:latest', PIN), (MODEL, '0'*64),
                           (MODEL, PIN[:12]), (MODEL, PIN.upper()), (MODEL, True)]:
            with self.subTest(model=model, pin=pin), self.assertRaises(ValueError):
                require_inventory_pin(wire({'models': [entry()]}), model, pin)

    def test_complete_response(self):
        self.assertEqual(extract_completion(wire(completion(context=[1, 2], thinking='')), MODEL),
                         b'{"advice":[]}')

    def test_completion_fail_closed(self):
        for changes in ({'model': 'qwen3:4b'}, {'done': False}, {'done': 1},
                        {'done_reason': 'length'}, {'response': ''}, {'response': []},
                        {'thinking': 'hidden'}, {'tool_calls': []}, {'error': 'failed'},
                        {'response': 'x'*16385}, {'response': '\ud800'}):
            with self.subTest(changes=str(changes)[:80]), self.assertRaises(ValueError):
                extract_completion(wire(completion(**changes)), MODEL)
        with self.assertRaises(ValueError):
            extract_completion(wire(completion()), 'remote:latest')

    def test_wire_rejection(self):
        for raw in (b'', b'\xff', b'[]', b'{"models":[],"models":[]}',
                    b'{"models":NaN}', b' '* (MAX_WIRE_BYTES + 1), '{}'):
            with self.subTest(raw=str(raw)[:80]), self.assertRaises(ValueError):
                require_inventory_pin(raw, MODEL, PIN)
            with self.subTest(raw=str(raw)[:80]), self.assertRaises(ValueError):
                extract_completion(raw, MODEL)

    def test_completion_does_not_certify_inner_advice(self):
        self.assertEqual(extract_completion(wire(completion(response='not JSON')), MODEL), b'not JSON')


if __name__ == '__main__':
    unittest.main()
