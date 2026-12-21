import json
import unittest
from unittest.mock import patch

from tools import boundary_lab as lab
from tools import coder_cases as coder


class BoundaryTests(unittest.TestCase):
    def test_reference_cases_cover_both_sides_and_equality(self):
        result = lab.exercise(lab.REFERENCES)
        self.assertEqual(result["coverage"], result["possible"])
        self.assertFalse(result["execution_authorized"])
        with self.assertRaises(ValueError):
            lab.exercise([])

    def test_generated_data_has_a_closed_schema(self):
        rows = [dict(zip(lab.FIELDS, row)) for row in lab.REFERENCES[:3]]
        def encode(items):
            return json.dumps({"cases": items})
        self.assertEqual(coder.decode(encode(rows), lab.FIELDS), list(lab.REFERENCES[:3]))
        for invalid in (rows[:2], rows * 2, [dict(rows[0], action="order")] + rows[1:]):
            with self.assertRaises(ValueError):
                coder.decode(encode(invalid), lab.FIELDS)
        for value in (True, -1, 1.1, "7", 10001, None):
            invalid = dict(rows[0])
            invalid[next(iter(invalid))] = value
            with self.assertRaises(ValueError):
                coder.decode(encode([invalid] + rows[1:]), lab.FIELDS)
        with self.assertRaises(ValueError):
            coder.decode('{"cases":[],"cases":[]}', lab.FIELDS)

    def test_model_is_pinned_and_cannot_inject_actions(self):
        row = dict(name=coder.MODEL, model=coder.MODEL, digest=coder.PIN)
        tags = json.dumps({"models": [row]}).encode()
        wrong = json.dumps({"models": [dict(row, digest="f"*64)]}).encode()
        cases = [dict(zip(lab.FIELDS, item)) for item in lab.REFERENCES[:3]]
        reply = dict(model=coder.MODEL, done=True, done_reason="stop", response=json.dumps({"cases": cases}))
        output = json.dumps(reply).encode()
        with patch.object(coder, "_request", side_effect=[tags, output, tags]) as calls:
            self.assertEqual(coder.propose(lab.PROMPT, lab.FIELDS), list(lab.REFERENCES[:3]))
            body = json.loads(calls.call_args_list[1].args[1])
            self.assertNotIn("tools", body)
            self.assertEqual(calls.call_args_list[1].args[0], "/api/generate")
        for sequence in ([wrong], [tags,output,wrong],
                         [tags,json.dumps(dict(reply,done=False)).encode(),tags],
                         [tags,json.dumps(dict(reply,tool_calls=[])).encode(),tags]):
            with patch.object(coder, "_request", side_effect=sequence):
                with self.assertRaises(ValueError):
                    coder.propose(lab.PROMPT,lab.FIELDS)
