"""Compose real lifecycle policy with an owned synthetic API, no native calls."""
import unittest

from nexus_exchange.windows_worker_cancel import _CancellationLatch
from nexus_exchange.windows_worker_run import _BoundWorkerRun, WorkerRunDenied
from test_windows_resume_admission import OwnedJob


class BoundWorkerIntegrationTests(unittest.TestCase):
    def test_cancel_before_resume_drains_exact_created_member(self):
        owned = OwnedJob()
        latch = _CancellationLatch(lambda: False)
        observe = owned.job._bind_exit_observer(20, exited=owned.exited)
        launch = owned.bind(halt_check=latch.halted)
        runner = _BoundWorkerRun(job=owned.job, launch=launch, observe=observe,
                                 exited=lambda: owned.exited(20), latch=latch,
                                 timeout_ms=100)
        try:
            latch.request()
            self.assertEqual(runner.run(approved=True), 'CANCELLED')
            self.assertEqual(owned.resumes, [])
            self.assertTrue(observe())
        finally:
            owned.job.close()

    def test_cancel_during_resume_denies_but_still_drains(self):
        owned = OwnedJob()
        latch = _CancellationLatch(lambda: False)
        observe = owned.job._bind_exit_observer(20, exited=owned.exited)

        def resume(thread):
            previous = owned.resume(thread)
            latch.request()
            return previous

        launch = owned.bind(resume=resume, halt_check=latch.halted)
        runner = _BoundWorkerRun(job=owned.job, launch=launch, observe=observe,
                                 exited=lambda: owned.exited(20), latch=latch,
                                 timeout_ms=100)
        try:
            with self.assertRaisesRegex(WorkerRunDenied, 'WORKER_RUN_FAILED'):
                runner.run(approved=True)
            self.assertEqual(owned.resumes, [30])
            self.assertTrue(observe())
        finally:
            owned.job.close()
