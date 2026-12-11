"""Deterministic regression for asynchronous native exit observation."""
import unittest
from unittest.mock import Mock

from nexus_exchange.windows_worker_job import JobDenied, _wait_empty


class WorkerDrainTests(unittest.TestCase):
    def setUp(self):
        self.now = 0

    def clock(self):
        return self.now

    def pause(self, seconds):
        self.now += round(seconds * 1_000_000_000)

    def drain(self, query, exited, budget=100):
        return _wait_empty(query, budget, clock=self.clock, pause=self.pause,
                           exited=exited)

    def test_empty_job_can_precede_signaled_process(self):
        query = Mock(side_effect=[0, 0, 0])
        exited = Mock(side_effect=[False, False, True])
        self.assertIsNone(self.drain(query, exited))
        self.assertEqual(query.call_count, 3)
        self.assertEqual(exited.call_count, 3)
        self.assertEqual(self.now, 50_000_000)

    def test_signaled_process_does_not_replace_empty_job(self):
        query = Mock(side_effect=[1, 0])
        exited = Mock(return_value=True)
        self.assertIsNone(self.drain(query, exited))
        self.assertEqual(query.call_count, 2)
        exited.assert_called_once_with()

    def test_exit_wait_uses_original_drain_deadline(self):
        query = Mock(side_effect=[1, 1, 1, 0])
        exited = Mock(return_value=False)
        with self.assertRaisesRegex(JobDenied, 'JOB_DRAIN_DEADLINE'):
            self.drain(query, exited)
        exited.assert_called_once_with()
        self.assertEqual(self.now, 100_000_000)

    def test_invalid_or_failed_exit_observation_denies(self):
        for callback in (lambda: 1, lambda: None, Mock(side_effect=OSError('private'))):
            with self.subTest(callback=callback), self.assertRaisesRegex(JobDenied, 'JOB_EXIT_UNCONFIRMED'):
                self.drain(lambda: 0, callback)

    def test_late_exit_observation_cannot_report_success(self):
        def exited():
            self.now = 100_000_000
            return True
        with self.assertRaisesRegex(JobDenied, 'JOB_DRAIN_DEADLINE'):
            self.drain(lambda: 0, exited)
