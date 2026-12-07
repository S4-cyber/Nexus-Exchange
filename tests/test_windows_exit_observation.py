"""Portable exact-handle exit observation regressions."""
import unittest
from unittest.mock import Mock, call

from nexus_exchange.windows_worker_job import JobDenied, _Job


class ExitObservationTests(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.api.active.return_value = 1
        self.job = _Job(self.api, 10)
        self.job.adopt_created_member(20, contains=Mock(return_value=True))
        self.exited = Mock(return_value=True)

    def observe(self, process=20):
        return self.job.confirm_created_exit(process, exited=self.exited)

    def terminate(self):
        self.job.terminate()
        self.api.active.return_value = 0

    def test_requires_termination_and_original_handle(self):
        with self.assertRaises(JobDenied):
            self.observe()
        self.terminate()
        for process in (21, True, 0, '20'):
            with self.assertRaises(JobDenied):
                self.observe(process)
        self.exited.assert_not_called()

    def test_fresh_exit_and_drain_each_time(self):
        self.terminate()
        self.assertIs(self.observe(), True)
        self.assertIs(self.observe(), True)
        self.assertEqual(self.exited.call_args_list, [call(20)] * 4)
        self.api.active.return_value = 1
        with self.assertRaises(JobDenied):
            self.observe()

    def test_rejects_non_boolean_or_changed_exit(self):
        self.terminate()
        for values in ((1,), (None,), (True, False)):
            self.exited.side_effect = values
            with self.assertRaises(JobDenied):
                self.observe()

    def test_callback_failure_redacted(self):
        self.terminate()
        self.exited.side_effect = OSError('private handle detail')
        with self.assertRaisesRegex(JobDenied, '^JOB_EXIT_UNCONFIRMED$'):
            self.observe()

    def test_closed_or_legacy_job_denied(self):
        self.terminate()
        self.job.close()
        with self.assertRaises(JobDenied):
            self.observe()
        legacy = _Job(self.api, 30)
        legacy.assign_suspended(20)
        legacy.terminate()
        with self.assertRaises(JobDenied):
            legacy.confirm_created_exit(20, exited=self.exited)
        self.exited.assert_not_called()

    def test_reentrant_observation_denied(self):
        self.terminate()
        def exited(process):
            with self.assertRaises(JobDenied):
                self.observe()
            return True
        self.exited.side_effect = exited
        self.assertIs(self.observe(), True)

    def test_close_during_observation_denied(self):
        self.terminate()
        def exited(process):
            self.job.close()
            return True
        self.exited.side_effect = exited
        with self.assertRaises(JobDenied):
            self.observe()

    def test_invalid_count_denied(self):
        self.terminate()
        self.api.active.return_value = False
        with self.assertRaises(JobDenied):
            self.observe()
