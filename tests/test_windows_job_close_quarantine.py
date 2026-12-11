"""An ambiguous native close must never reuse a potentially recycled handle."""
import unittest
from threading import Thread
from unittest.mock import Mock

from nexus_exchange.windows_worker_job import _Job, JobDenied


class JobCloseQuarantineTests(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.api.active.return_value = 1
        self.job = _Job(self.api, 10)
        self.job.adopt_created_member(20, contains=lambda *_: True)
        self.observe = self.job._bind_exit_observer(20, exited=lambda _: True)
        self.launch = self.job._bind_created_resume(20, 30,
            contains=lambda *_: True, resume=Mock(return_value=1),
            halt_check=lambda: False)
        self.api.reset_mock()

    def assert_quarantined(self):
        for action in (self.job.close, self.job.active, self.job.terminate,
                       self.observe, lambda: self.launch(approved=True)):
            with self.subTest(action=action), self.assertRaises(JobDenied):
                action()
        self.assertEqual(self.api.mock_calls, [unittest.mock.call.close(10)])

    def test_ambiguous_close_consumes_handle_and_redacts_error(self):
        self.api.close.side_effect = OSError('private handle details')
        with self.assertRaisesRegex(JobDenied, '^JOB_CLOSE_FAILED$'):
            self.job.close()
        self.assert_quarantined()

    def test_interrupted_close_stays_quarantined(self):
        self.api.close.side_effect = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.job.close()
        self.assert_quarantined()

    def test_successful_close_idempotent(self):
        self.job.close()
        self.job.close()
        self.api.close.assert_called_once_with(10)
        with self.assertRaises(JobDenied):
            self.observe()

    def test_close_callback_cannot_reenter_or_access_handle(self):
        def closing(handle):
            self.assertEqual(handle, 10)
            for action in (self.job.close, self.job.active, self.job.terminate,
                           self.observe, lambda: self.launch(approved=True)):
                with self.assertRaises(JobDenied):
                    action()
        self.api.close.side_effect = closing
        self.job.close()
        self.job.close()
        self.assertEqual(self.api.mock_calls, [unittest.mock.call.close(10)])

    def test_foreign_close_does_not_consume_owner_handle(self):
        errors = []
        def foreign():
            try:
                self.job.close()
            except JobDenied as exc:
                errors.append(str(exc))
        thread = Thread(target=foreign)
        thread.start()
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, ['JOB_OWNER_REQUIRED'])
        self.api.close.assert_not_called()
        self.job.close()
        self.api.close.assert_called_once_with(10)

    def test_prior_drain_observation_invalidated_by_failed_close(self):
        self.job.terminate()
        self.api.active.return_value = 0
        self.assertTrue(self.observe())
        self.api.close.side_effect = OSError()
        with self.assertRaises(JobDenied):
            self.job.close()
        self.api.reset_mock()
        with self.assertRaises(JobDenied):
            self.observe()
        self.assertEqual(self.api.mock_calls, [])
