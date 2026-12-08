import unittest
from threading import Thread
from unittest.mock import Mock

from nexus_exchange.windows_worker_cancel import _CancellationLatch
from nexus_exchange.windows_worker_run import _BoundWorkerRun, WorkerRunDenied


class WorkerRunTests(unittest.TestCase):
    def setup_run(self, **changes):
        self.events = []
        self.latch = _CancellationLatch(lambda: False)
        self.job = Mock()
        self.job.terminate.side_effect = lambda: self.events.append('terminate')
        self.job.wait_empty.side_effect = lambda _, **kw: self.events.append('drain')
        self.launch = Mock(side_effect=lambda **_: self.events.append('launch'))
        self.observe = Mock(side_effect=self.observe_exit)
        self.exited = Mock(return_value=True)
        opts = dict(job=self.job, launch=self.launch, observe=self.observe,
                    exited=self.exited, latch=self.latch, timeout_ms=100,
                    drain_ms=100)
        return _BoundWorkerRun(**dict(opts, **changes))

    def observe_exit(self):
        self.events.append('observe')
        return True

    def test_normal_exit_is_observed_after_job_termination(self):
        run = self.setup_run()
        self.assertEqual(run.run(approved=True), 'EXIT_OBSERVED')
        self.assertEqual(self.events, ['launch', 'terminate', 'drain', 'observe'])
        with self.assertRaises(WorkerRunDenied):
            run.run(approved=True)
        self.launch.assert_called_once()

    def test_cancel_before_launch_still_drains(self):
        run = self.setup_run()
        self.latch.request()
        self.assertEqual(run.run(approved=True), 'CANCELLED')
        self.launch.assert_not_called()
        self.assertEqual(self.events, ['terminate', 'drain', 'observe'])

    def test_cancel_during_exit_observation_wins(self):
        run = self.setup_run()
        def cancelled():
            self.latch.request()
            return True
        self.exited.side_effect = cancelled
        self.assertEqual(run.run(approved=True), 'CANCELLED')
        self.assertEqual(self.events, ['launch', 'terminate', 'drain', 'observe'])

    def test_invalid_exit_state_denies_after_cleanup(self):
        run = self.setup_run()
        self.exited.return_value = 1
        with self.assertRaises(WorkerRunDenied):
            run.run(approved=True)
        self.assertEqual(self.events, ['launch', 'terminate', 'drain', 'observe'])

    def test_ambiguous_cleanup_cannot_report_success(self):
        run = self.setup_run()
        self.observe.side_effect = None
        self.observe.return_value = False
        with self.assertRaisesRegex(WorkerRunDenied, 'WORKER_DRAIN_UNCONFIRMED'):
            run.run(approved=True)
        self.job.wait_empty.assert_called_once_with(100, exited=self.exited)

    def test_cross_thread_cannot_consume_attempt(self):
        run = self.setup_run()
        errors = []
        def other():
            try:
                run.run(approved=True)
            except Exception as exc:
                errors.append(exc)
        thread = Thread(target=other)
        thread.start()
        thread.join()
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], WorkerRunDenied)
        self.assertEqual(self.events, [])
        self.assertEqual(run.run(approved=True), 'EXIT_OBSERVED')

    def test_launch_interrupt_still_drains(self):
        run = self.setup_run()
        self.launch.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            run.run(approved=True)
        self.assertEqual(self.events, ['terminate', 'drain', 'observe'])

    def test_deadline_after_launch_prevents_exit_success(self):
        from unittest.mock import patch
        run = self.setup_run()
        with patch('nexus_exchange.windows_worker_run.monotonic_ns', side_effect=[0, 0, 100_000_000]):
            self.assertEqual(run.run(approved=True), 'TIMED_OUT')
        self.exited.assert_not_called()
        self.assertEqual(self.events, ['launch', 'terminate', 'drain', 'observe'])

    def test_unapproved_attempt_does_not_launch(self):
        run = self.setup_run()
        with self.assertRaises(WorkerRunDenied):
            run.run(approved=1)
        self.launch.assert_not_called()
        self.assertEqual(self.events, ['terminate', 'drain', 'observe'])
