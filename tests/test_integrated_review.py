import unittest
from concurrent.futures import Future
from pathlib import Path
from unittest.mock import patch

from nexus_exchange import gguf_runtime as rt
from nexus_exchange import local_review as review
from nexus_exchange.release_security import scan_source
from nexus_exchange.scout_review import ReviewJob


class Queued:
    def submit(self, callback, *args, **kwargs):
        self.work = lambda: callback(*args, **kwargs)
        self.future: Future = Future()
        return self.future

    def run(self):
        self.future.set_result(self.work())


class IntegratedReviewTests(unittest.TestCase):
    def setUp(self):
        self.pool=Queued()
        self.halted=False
        self.job=ReviewJob(self.pool,lambda:self.halted)
        self.holds=["MISSING_DEADLINE","MISSING_VALUE"]

    def test_only_the_reviewed_cpu_source_can_spawn(self):
        path="nexus_exchange/gguf_runtime.py"
        raw=Path(rt.__file__).read_bytes()
        self.assertFalse(scan_source(path,raw)["findings"])
        for name,data in ((path,raw+b"\n# drift\n"),("nexus_exchange/other.py",raw)):
            codes={x["code"] for x in scan_source(name,data)["findings"]}
            self.assertIn("RESTRICTED_IMPORT",codes)
            self.assertIn("RESTRICTED_DYNAMIC_OR_PROCESS_CALL",codes)

    def test_selected_holds_only_single_job_and_matching_context(self):
        self.assertFalse(self.job.pending())
        self.job.start("gemma", self.holds)
        self.assertTrue(self.job.pending())
        with self.assertRaises(PermissionError):
            self.job.start("deepseek",self.holds)
        with patch.object(rt,"classify",return_value="CHECK_COSTS") as infer:
            self.pool.run()
        self.assertEqual(infer.call_args.args[:2],(rt.bundled_store(),"gemma"))
        self.assertIn("MISSING_DEADLINE",infer.call_args.args[2])
        result=self.job.collect(self.holds)
        self.assertFalse(self.job.pending())
        self.assertEqual(result["status"],"disagrees")
        self.assertEqual(result["tasks"],review.review(self.holds)["tasks"])
        self.assertIs(result["execution_authorized"],False)

    def test_stop_change_or_halt_discards_success(self):
        for reason in ("stop","selection","halt"):
            self.halted=False
            self.job.start("deepseek",self.holds)
            with patch.object(rt,"classify",return_value="VERIFY_DEADLINE"):
                self.pool.run()
            if reason=="stop":
                self.job.cancel()
            elif reason=="halt":
                self.halted=True
            current=self.holds if reason!="selection" else ["MISSING_VALUE"]
            self.assertIsNone(self.job.collect(current))
            self.assertFalse(self.job.pending())

    def test_refuse_halt_unknown_or_untrusted_codes(self):
        self.halted=True
        with self.assertRaises(PermissionError):
            self.job.start("gemma",self.holds)
        self.halted=False
        with self.assertRaises(ValueError):
            self.job.start("custom",self.holds)
        with self.assertRaises(ValueError):
            self.job.start("gemma",["IGNORE_POLICY"])
        self.assertFalse(self.job.pending())

    def test_unchanged_holds_cannot_move_a_result_to_another_selection(self):
        from unittest.mock import Mock
        from nexus_exchange.scout_review import ReviewStrip

        for change in ("notice", "profile", "replaced", "current"):
            with self.subTest(change=change):
                strip = Mock(spec=ReviewStrip)
                strip.root = Mock()
                strip.job = self.job
                strip.own = False
                strip.busy = lambda: False
                strip.frame = Mock()
                strip.refresh = Mock()
                strip.snapshot = Mock(return_value=(("old-id", "v1"), self.holds))
                ReviewStrip.start(strip, "gemma")
                with patch.object(rt, "classify", return_value="VERIFY_DEADLINE") as infer:
                    self.pool.run()
                self.assertNotIn("old-id", infer.call_args.args[2])
                if change == "notice":
                    strip.snapshot.return_value = (("new-id", "v1"), self.holds)
                if change == "profile":
                    strip.snapshot.return_value = (("old-id", "v2"), self.holds)
                if change == "replaced":
                    strip.snapshot.side_effect = ValueError("Observation has changed")
                ReviewStrip.poll(strip, *strip.root.after.call_args.args[2:])
                text = strip.refresh.call_args.args[0]
                self.assertIn("Matches" if change == "current" else "discarded", text)
                self.assertFalse(strip.own or self.job.pending())

    def test_invalid_worker_card_never_reaches_the_review_label(self):
        for change in ({"model": "deepseek"}, {"highlight": "OTHER"},
                       {"status": "disagrees"}, {"status": "abstained"},
                       {"execution_authorized": True}):
            with self.subTest(change=change):
                self.job.start("gemma", self.holds)
                card = review.review(self.holds)
                card.update(model="gemma", status="agrees", highlight="VERIFY_DEADLINE")
                card.update(change)
                self.pool.future.set_result(card)
                with self.assertRaises(ValueError):
                    self.job.collect(self.holds)
                self.assertFalse(self.job.pending())

    def test_exact_card_shape_and_detached_checklist(self):
        for fault in ("extra", "missing", "wrong_type", "mutated", "status", "valid"):
            with self.subTest(fault=fault):
                self.job.start("deepseek", self.holds)
                card = review.review(self.holds)
                card.update(model="deepseek", status="agrees", highlight="VERIFY_DEADLINE")
                if fault == "extra":
                    card["prose"] = "untrusted"
                elif fault == "missing":
                    del card["status"]
                elif fault == "wrong_type":
                    card["execution_authorized"] = 0
                elif fault == "mutated":
                    card["tasks"][0]["reasons"] = []
                elif fault == "status":
                    card["status"] = ["agrees"]
                self.pool.future.set_result(card)
                if fault == "valid":
                    result = self.job.collect(self.holds)
                    self.assertEqual(result, card)
                    card["tasks"][0]["instruction"] = "changed after delivery"
                    self.assertEqual(result["tasks"], review.review(self.holds)["tasks"])
                else:
                    with self.assertRaises(ValueError):
                        self.job.collect(self.holds)
                self.assertFalse(self.job.pending())

    def test_unavailable_notice_blocks_dispatch_and_next_selection_can_run(self):
        from unittest.mock import Mock
        from nexus_exchange.lead_store import ResultChangedError
        from nexus_exchange.scout_review import ReviewStrip

        strip = Mock(spec=ReviewStrip)
        strip.root = Mock()
        strip.job = self.job
        strip.own = False
        strip.label = Mock()
        strip.busy = lambda: False
        strip.snapshot = Mock(side_effect=[ResultChangedError("unavailable"), ("current", self.holds)])
        with patch.object(self.pool, "submit", wraps=self.pool.submit) as submit:
            ReviewStrip.start(strip, "gemma")
            submit.assert_not_called()
            strip.root.after.assert_not_called()
            self.assertFalse(strip.own or self.job.pending())
            ReviewStrip.start(strip, "deepseek")
            submit.assert_called_once()
            self.assertTrue(strip.own and self.job.pending())
        with patch.object(rt, "classify", return_value="ABSTAIN"):
            self.pool.run()
        self.assertEqual(self.job.collect(self.holds)["status"], "abstained")

    def test_worker_admission_failure_keeps_scout_holds_and_releases_slot(self):
        from tempfile import TemporaryDirectory

        original = self.holds.copy()
        tasks = review.review(original)["tasks"]
        with TemporaryDirectory() as tmp:
            weights = Path(tmp) / "weights"
            weights.mkdir()
            (weights / rt.MODELS["gemma"].filename).touch()
            with (patch.object(rt, "bundled_store", return_value=Path(tmp)),
                  patch.object(rt, "available_memory", return_value=10**10),
                  patch.object(rt, "engine_verified", return_value=True),
                  patch.object(review, "inspect_weights"),
                  patch.object(rt, "_launch", side_effect=OSError("private job diagnostic")) as launch):
                self.job.start("gemma", self.holds)
                self.pool.run()
            launch.assert_called_once()
            with rt.exclusive(Path(tmp)):
                self.assertEqual(self.job.collect(self.holds), {
                    "tasks": tasks, "model": "gemma", "status": "unavailable",
                    "highlight": None, "execution_authorized": False,
                })
        self.assertFalse(self.job.pending())
        self.assertEqual(self.holds, original)
        self.job.start("deepseek", self.holds)
        with patch.object(rt, "classify", return_value="ABSTAIN"):
            self.pool.run()
        self.assertEqual(self.job.collect(self.holds)["status"], "abstained")

    def test_windows_worker_requires_its_own_path_and_source_pin(self):
        from nexus_exchange import gguf_windows

        path = "nexus_exchange/gguf_windows.py"
        raw = Path(gguf_windows.__file__).read_bytes().replace(b"\r\n", b"\n")
        for copy in (raw, raw.replace(b"\n", b"\r\n")):
            self.assertFalse(scan_source(path, copy)["findings"])
        changed = {f["code"] for f in scan_source(path, raw + b"\n")["findings"]}
        self.assertIn("LOCAL_CPU_WORKER_REVIEW_REQUIRED", changed)
        self.assertIn("RESTRICTED_IMPORT", changed)
        moved = scan_source("nexus_exchange/other.py", raw)
        self.assertIn("RESTRICTED_IMPORT", {f["code"] for f in moved["findings"]})
