"""Real lifecycle policy, synthetic OS operations; no process is launched."""
import unittest
from threading import Thread
from unittest.mock import Mock

from nexus_exchange.windows_worker_cancel import _CancellationLatch
from nexus_exchange.windows_worker_job import _Job, JobDenied
from nexus_exchange.windows_worker_run import _BoundWorkerRun, WorkerRunDenied


class WorkerBindingTests(unittest.TestCase):
    def setUp(self):
        self.members = 1
        self.api = Mock()
        self.api.active.side_effect = lambda _: self.members
        self.api.terminate.side_effect = lambda _: self.finish()
        self.job = _Job(self.api, 10)
        self.contains = Mock(side_effect=lambda j, p: j == 10 and p == 20 and self.members == 1)
        self.job.adopt_created_member(20, contains=self.contains)
        self.latch = _CancellationLatch(lambda: False)
        self.resume = Mock(side_effect=lambda _: self.finish() or 1)
        self.exited = Mock(side_effect=lambda p: p == 20 and self.members == 0)
        self.addCleanup(self.job.close)

    def finish(self):
        self.members = 0

    def bind(self, **changes):
        opts = dict(job=self.job, process_handle=20, thread_handle=30,
                    contains=self.contains, resume=self.resume, exited=self.exited,
                    latch=self.latch, timeout_ms=1000, drain_ms=1000)
        return _BoundWorkerRun.bind_created_member(**dict(opts, **changes))

    def test_exact_member_is_used_for_resume_and_exit(self):
        runner = self.bind()
        self.assertEqual(runner.run(approved=True), 'EXIT_OBSERVED')
        self.resume.assert_called_once_with(30)
        self.assertEqual([c.args for c in self.exited.call_args_list], [(20,)] * 4)
        self.api.terminate.assert_called_once_with(10)
        with self.assertRaises(JobDenied):
            self.bind()
        with self.assertRaises(WorkerRunDenied):
            runner.run(approved=True)

    def test_same_latch_cancels_before_resume_and_drains_exact_member(self):
        runner = self.bind()
        self.latch.request()
        self.assertEqual(runner.run(approved=True), 'CANCELLED')
        self.resume.assert_not_called()
        self.assertEqual([c.args for c in self.exited.call_args_list], [(20,)] * 3)
        self.assertEqual(self.job.active(), 0)

    def test_zero_count_before_child_signal_still_drains(self):
        runner = self.bind()
        self.latch.request()
        self.exited.side_effect = [False, True, True, True]
        self.assertEqual(runner.run(approved=True), 'CANCELLED')
        self.resume.assert_not_called()
        self.assertEqual([c.args for c in self.exited.call_args_list], [(20,)] * 4)
        self.assertEqual(self.job.active(), 0)

    def test_wrong_handle_does_not_consume_valid_binding(self):
        with self.assertRaises(JobDenied):
            self.bind(process_handle=21)
        self.assertEqual(self.bind().run(approved=True), 'EXIT_OBSERVED')

    def test_invalid_configuration_does_not_consume_valid_binding(self):
        for changes in (dict(timeout_ms=True), dict(drain_ms=0), dict(thread_handle=20),
                        dict(thread_handle=False), dict(exited=None), dict(latch=object())):
            with self.subTest(changes=changes), self.assertRaises((ValueError, TypeError)):
                self.bind(**changes)
        self.assertEqual(self.bind().run(approved=True), 'EXIT_OBSERVED')

    def test_foreign_latch_owner_denied_before_binding(self):
        latches = []
        thread = Thread(target=lambda: latches.append(_CancellationLatch(lambda: False)))
        thread.start()
        thread.join()
        with self.assertRaises(WorkerRunDenied):
            self.bind(latch=latches[0])
        self.assertEqual(self.bind().run(approved=True), 'EXIT_OBSERVED')
