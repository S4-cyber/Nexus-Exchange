"""A native callback cannot turn a consumed job handle into success evidence."""
import unittest
from unittest.mock import Mock

from nexus_exchange.windows_worker_job import JobDenied, _Job


class JobObservationLifetimeTests(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.api.active.return_value = 0
        self.job = _Job(self.api, 10)

    def test_assignment_return_after_close_is_denied(self):
        self.api.assign.side_effect = lambda *_: self.job.close()
        with self.assertRaises(JobDenied):
            self.job.assign_suspended(20)
        self.assertFalse(self.job._assigned)
        self.api.close.assert_called_once_with(10)

    def test_termination_return_after_close_is_denied(self):
        self.job.assign_suspended(20)
        self.api.terminate.side_effect = lambda *_: self.job.close()
        with self.assertRaises(JobDenied):
            self.job.terminate()
        self.assertFalse(self.job._terminated)
        self.api.close.assert_called_once_with(10)

    def test_active_zero_after_close_is_not_evidence(self):
        self.job.assign_suspended(20)

        def count(_):
            self.job.close()
            return 0

        self.api.active.side_effect = count
        with self.assertRaises(JobDenied):
            self.job.active()
        self.api.close.assert_called_once_with(10)

    def test_exit_callback_cannot_close_then_report_drain(self):
        self.job.assign_suspended(20)
        self.job.terminate()

        def exited():
            self.job.close()
            return True

        with self.assertRaises(JobDenied):
            self.job.wait_empty(1000, exited=exited)
        self.api.close.assert_called_once_with(10)

    def test_ambiguous_close_swallowed_by_exit_callback_still_denies_drain(self):
        self.job.assign_suspended(20)
        self.job.terminate()
        self.api.close.side_effect = OSError('private detail')

        def exited():
            try:
                self.job.close()
            except JobDenied:
                pass
            return True

        with self.assertRaises(JobDenied):
            self.job.wait_empty(1000, exited=exited)
        self.api.close.assert_called_once_with(10)

    def test_normal_drain_and_idempotent_close(self):
        self.job.assign_suspended(20)
        self.job.terminate()
        self.assertEqual(self.job.active(), 0)
        self.assertIsNone(self.job.wait_empty(1000, exited=lambda: True))
        self.job.close()
        self.job.close()
        self.api.close.assert_called_once_with(10)
