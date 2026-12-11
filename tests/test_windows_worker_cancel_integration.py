"""Compose the cancellation signal with the existing private job lifecycle."""
import unittest
from unittest.mock import Mock

from nexus_exchange.windows_worker_cancel import _CancellationLatch
from nexus_exchange.windows_worker_job import _Job, JobDenied


class CancellationJobIntegrationTests(unittest.TestCase):
    def test_cancel_before_or_during_resume_requires_owner_cleanup(self):
        for before_resume in (True, False):
            with self.subTest(before_resume=before_resume):
                api = Mock()
                api.active.return_value = 1
                job = _Job(api, 10)
                latch = _CancellationLatch(lambda: False)
                contains = Mock(return_value=True)
                job.adopt_created_member(20, contains=contains)
                observe = job._bind_exit_observer(20, exited=lambda _: True)

                def resume(_thread):
                    latch.request()
                    return 1

                native_resume = Mock(side_effect=resume)
                launch = job._bind_created_resume(
                    20, 30, contains=contains, resume=native_resume,
                    halt_check=latch.halted)
                if before_resume:
                    latch.request()
                with self.assertRaises(JobDenied):
                    launch(approved=True)
                self.assertEqual(native_resume.call_count, 0 if before_resume else 1)
                self.assertIs(latch.halted(), True)
                with self.assertRaises(JobDenied):
                    launch(approved=True)
                self.assertEqual(native_resume.call_count, 0 if before_resume else 1)
                with self.assertRaises(JobDenied):
                    observe()
                job.terminate()
                api.active.return_value = 0
                job.wait_empty(100)
                self.assertIs(observe(), True)
                job.close()
