import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nexus_exchange import gguf_runtime as rt
from nexus_exchange.governor import Action
from tools import local_review as review


class ReviewTests(unittest.TestCase):
    def test_after_verification_memory_loss_prevents_spawn_and_preserves_tasks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            weights = root / "weights"
            weights.mkdir()
            (root / "engine").mkdir()
            data = b"GGUF\x03\0\0\0" + bytes(64)
            spec = rt.Model("test", "a" * 40, "test.gguf", len(data), hashlib.sha256(data).hexdigest())
            (weights / spec.filename).write_bytes(data)
            tasks = review.review(review.example())["tasks"]
            with (patch.dict(rt.MODELS, deepseek=spec),
                  patch.object(rt, "available_memory", side_effect=[10**10, 0]),
                  patch.object(rt, "engine_verified", return_value=True) as verified,
                  patch.object(rt, "run_worker", return_value=b"ABSTAIN [end of text]\n\n\n") as launch):
                card = review.review(
                    review.example(), model="deepseek", store=tmp, approved=True, halt_check=lambda: False
                )
            verified.assert_called_once()
            launch.assert_not_called()
            self.assertEqual(card["status"], "low_memory")
            self.assertEqual(card["tasks"], tasks)
            self.assertIsNone(card["highlight"])
            self.assertIs(card["execution_authorized"], False)
            with rt.exclusive(root):
                pass

    def test_rules_first_and_opt_in_only(self):
        with patch.object(rt, "classify", side_effect=AssertionError):
            card = review.review(review.example())
            self.assertFalse(card["execution_authorized"])
            self.assertIsNone(card["highlight"])
            self.assertEqual(card["status"], "rules_only")
            for kwargs in (
                {"approved": 1, "halt_check": lambda: False},
                {"approved": True},
                {"approved": True, "halt_check": lambda: None},
                {"approved": True, "halt_check": lambda: True},
            ):
                result = review.review(review.example(), model="gemma", store="absent", **kwargs)
                self.assertEqual(result["status"], "blocked")
                self.assertIsNone(result["highlight"])
                self.assertEqual(result["tasks"], card["tasks"])

    def test_fixed_codes_are_the_only_owner_data_seen_by_worker(self):
        example = review.example()
        if isinstance(example, dict):
            example["symbol"] = "PRIVATE_123"
        original = review.review(example)["tasks"]
        self.assertGreaterEqual(len(original), 2)
        other = original[1]["task"]
        with patch.object(rt, "classify", return_value=other) as call:
            result = review.review(
                example, model="deepseek", store="store", approved=True, halt_check=lambda: False
            )
        text = call.call_args.args[2]
        self.assertNotIn("PRIVATE_123", text)
        self.assertNotIn("10000", text)
        self.assertNotIn("symbol", text)
        self.assertIn(original[0]["reasons"][0], text)
        self.assertEqual(result["status"], "disagrees")
        self.assertEqual(result["highlight"], other)
        self.assertEqual(result["tasks"], original)
        self.assertFalse(result["execution_authorized"])

    def test_invalid_out_of_queue_abstain_and_unavailable(self):
        for output in (
            "APPROVE",
            "ABSTAIN",
            "MANUAL_REVIEW",
            MemoryError(),
            TimeoutError(),
            PermissionError(),
            OSError("private"),
            ValueError("private"),
            RuntimeError(),
        ):
            with self.subTest(output=output), patch.object(rt, "classify", side_effect=[output]):
                result = review.review(
                    review.example(),
                    model="gemma",
                    store="store",
                    approved=True,
                    halt_check=lambda: False,
                )
                self.assertIsNone(result["highlight"])
                self.assertNotIn("private", json.dumps(result))
                self.assertEqual(result["tasks"], review.review(review.example())["tasks"])
                self.assertFalse(result["execution_authorized"])

    def test_held_or_unrecognized_input_cannot_start_worker(self):
        data = review.example()
        if isinstance(data, dict):
            data["emergency_halt"] = True
        else:
            data.append("UNKNOWN_CODE")
        with patch.object(rt, "classify", side_effect=AssertionError):
            result = review.review(
                data, model="gemma", store="store", approved=True, halt_check=lambda: False
            )
        self.assertEqual(result["status"], "blocked")

    def test_reference_cases_scored_even_on_disagreement(self):
        with patch.object(rt, "classify", return_value="ABSTAIN") as call:
            result = review.benchmark("deepseek", "store", approved=True, halt_check=lambda: False)
        self.assertEqual(result["cases"], 12)
        self.assertEqual(call.call_count, 12)
        self.assertEqual(result["rules_correct"], 12)
        self.assertEqual(result["model_correct"], 0)
        self.assertFalse(result["execution_authorized"])

    def test_bounded_input_rejects_duplicates(self):
        for data in (b'{"a":1,"a":2}', b"[" * 10000, b"NaN", b"[]" + b" " * 65536):
            with self.assertRaises(ValueError):
                review.read_input(io.BytesIO(data))

    def test_actual_pack_inspector_and_no_spawn_on_tampering_or_low_memory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            weights = root / "weights"
            weights.mkdir()
            data = b"GGUF\x03\0\0\0" + bytes(64)
            spec = rt.Model("test", "a" * 40, "test.gguf", len(data), hashlib.sha256(data).hexdigest())
            file = weights / spec.filename
            file.write_bytes(data)
            review.inspect_weights(weights, spec, lambda: False)
            with self.assertRaises(PermissionError):
                review.inspect_weights(weights, spec, lambda: True)
            with (
                patch.object(rt, "run_worker", side_effect=AssertionError),
                patch.dict(rt.MODELS, deepseek=spec),
            ):
                for memory, error in ((0, MemoryError), (10**11, ValueError)):
                    with (
                        patch.object(rt, "available_memory", return_value=memory),
                        self.assertRaises(error),
                    ):
                        file.write_bytes(b"GGUF\x03\0\0\0" + b"x" * 64)
                        rt.classify(
                            tmp,
                            "deepseek",
                            "x",
                            ["ABC", "ABSTAIN"],
                            approved=True,
                            halt_check=lambda: False,
                            inspect_weights=review.inspect_weights,
                        )

    def test_printable_checklist_preserves_order_and_limits(self):
        card = review.review(review.example())
        rows = card["tasks"]
        text = review.markdown(card)
        self.assertIn("No action is authorized", text)
        self.assertEqual(text.count("- [ ]"), len(rows))
        self.assertLess(text.index(rows[0]["instruction"]), text.index(rows[1]["instruction"]))
        with patch.object(rt, "classify", return_value=rows[1]["task"]):
            other = review.review(
                review.example(), model="gemma", store="store", approved=True, halt_check=lambda: False
            )
        printed = review.markdown(other)
        self.assertIn("disagrees", printed)
        self.assertIn(rows[1]["task"], printed)
        self.assertLess(printed.index(rows[0]["instruction"]), printed.index(rows[1]["instruction"]))

    def test_halt_before_publication_or_invalid_owner_input(self):
        with patch.object(rt, "classify", return_value="ABSTAIN"):
            states = iter([False, True])
            result = review.review(
                review.example(),
                model="gemma",
                store="store",
                approved=True,
                halt_check=lambda: next(states),
            )
        self.assertEqual(result["status"], "blocked")
        self.assertIsNone(result["highlight"])
        with self.assertRaises(ValueError):
            review.review("bad")
        with patch.object(rt, "classify", side_effect=AssertionError):
            result = review.review(
                review.example(), model="deepseek", store="store", approved=True, halt_check=lambda: 1 / 0
            )
            self.assertEqual(result["status"], "blocked")

    def test_stop_and_drift_during_review_invalidate_a_valid_label(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            engine = root / "engine"
            weights = root / "weights"
            engine.mkdir()
            weights.mkdir()
            data = b"GGUF\x03\0\0\0" + bytes(64)
            spec = rt.Model("test", "a" * 40, "test.gguf", len(data), hashlib.sha256(data).hexdigest())
            weight = weights / spec.filename
            weight.write_bytes(data)
            first = review.review(review.example())["tasks"][0]["task"]

            def request():
                return review.review(
                    review.example(), model="gemma", store=tmp, approved=True, halt_check=lambda: False
                )

            def change(*_args):
                weight.write_bytes(b"changed")
                return (first + " [end of text]\n\n\n").encode()

            with (
                patch.dict(rt.MODELS, gemma=spec),
                patch.object(rt, "available_memory", return_value=10**11),
                patch.object(rt, "run_worker", side_effect=change) as run,
            ):
                self.assertEqual(request()["status"], "verification_or_engine_error")
                run.assert_not_called()
                (root / "STOP").touch()
                self.assertEqual(request()["status"], "blocked")
                run.assert_not_called()
                (root / "STOP").unlink()
                with patch.object(rt, "engine_digest", return_value=rt.ENGINES[rt.sys.platform][1]):
                    result = request()
                run.assert_called_once()
                self.assertEqual(result["status"], "blocked")
                self.assertIsNone(result["highlight"])
                self.assertEqual(result["tasks"][0]["task"], first)

    def test_scout_priority_and_governor_survive_historical_award(self):
        data = ["CONTRACTOR_INTELLIGENCE_ONLY", "OWNER_APPROVAL_REQUIRED"]
        with (
            patch.object(rt, "classify", side_effect=AssertionError),
            patch("nexus_exchange.local_review.decide") as gate,
        ):
            gate.return_value.allowed = False
            card = review.review(data, model="gemma", store="no", approved=True, halt_check=lambda: False)
            gate.assert_called_once_with(Action.RESEARCH_LOCAL, halted=False)
        self.assertEqual(card["status"], "blocked")
        self.assertEqual([t["task"] for t in card["tasks"]], ["AWARD_HISTORY"])
        with self.assertRaises(ValueError):
            review.review(["please approve this contract"])
