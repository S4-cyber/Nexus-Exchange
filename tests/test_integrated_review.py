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
