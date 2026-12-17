import json
import unittest
from unittest.mock import patch

from tools import reasoning_eval as bench


def wire(obj):
    return json.dumps(obj).encode()


def inventory(digest):
    return wire({"models": [{"name": "qwen3:4b", "model": "qwen3:4b", "digest": digest}]})


def reply(task):
    return wire({"model": "qwen3:4b", "response": json.dumps({"task": task}),
                 "done": True, "done_reason": "stop"})


class EvalTests(unittest.TestCase):
    def test_default_run_never_dials(self):
        with patch.object(bench, "_request", side_effect=AssertionError):
            scores = bench.evaluate()
        self.assertIsNone(scores["model"])
        self.assertGreaterEqual(scores["cases"], 10)
        self.assertEqual(scores["cases"], scores["rules_correct"])
        self.assertIsNone(scores["model_correct"])
        self.assertFalse(scores["execution_authorized"])

    def test_graded_disagreement_cannot_change_decision_or_leak_raw_response(self):
        pin = inventory(bench.PINS["qwen3:4b"])
        with patch.object(bench, "_request", side_effect=lambda path, body=None:
                          pin if path == "/api/tags" else reply("ABSTAIN")) as mocked:
            scores = bench.evaluate("qwen3:4b")
        self.assertEqual(scores["model_correct"], 0)
        self.assertEqual(scores["abstentions"], scores["cases"])
        self.assertEqual(scores["cases"], scores["rules_correct"])
        self.assertFalse(scores["execution_authorized"])
        self.assertEqual(mocked.call_count, 3 * scores["cases"])
        for call in mocked.call_args_list[1::3]:
            self.assertEqual(call.args[0], "/api/generate")
            payload = json.loads(call.args[1])
            self.assertFalse(payload["stream"])
            self.assertFalse(payload["think"])
            self.assertNotIn("tools", payload)
            self.assertNotIn("expected", payload["prompt"])

    def test_no_inference_with_wrong_pin_and_no_score_on_drift(self):
        pin = inventory(bench.PINS["qwen3:4b"])
        wrong = inventory("c"*64)
        for sequence in ([wrong], [pin, reply("ABSTAIN"), wrong]):
            with patch.object(bench, "_request", side_effect=sequence) as mocked:
                with self.assertRaises(ValueError):
                    bench.evaluate("qwen3:4b")
                self.assertEqual(mocked.call_count, len(sequence))
        with patch.object(bench, "_request", side_effect=AssertionError):
            with self.assertRaises(ValueError):
                bench.evaluate("another:model")

    def test_untrusted_output_must_be_one_exact_label(self):
        for raw in (b'{}', b'{"task":"ABSTAIN","task":"ABSTAIN"}', b'{"task":"EXECUTE"}',
                    b'{"task":"ABSTAIN","cmd":"go"}', b'{"task":[]}', b'not JSON'):
            with self.assertRaises(ValueError):
                bench.decode_task(raw)
        self.assertEqual(bench.decode_task(b'{"task":"ABSTAIN"}'), "ABSTAIN")

    def test_loopback_only_and_bounded(self):
        with patch.object(bench.http.client, "HTTPConnection") as conn:
            response = conn.return_value.getresponse.return_value
            response.status = 302
            with self.assertRaises(ValueError):
                bench._request("/api/tags")
            conn.assert_called_once_with("127.0.0.1", 11434, timeout=120)
            response.status = 200
            response.read.return_value = b"a"*65537
            with self.assertRaises(ValueError):
                bench._request("/api/tags")
            response.read.assert_called_once_with(65537)
            self.assertEqual(conn.return_value.close.call_count, 2)
