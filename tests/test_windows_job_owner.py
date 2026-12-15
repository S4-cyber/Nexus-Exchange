"""Thread ownership is required even before activation and during cleanup."""
import threading
import unittest
from unittest.mock import Mock

from nexus_exchange.windows_worker_job import _Job, JobDenied


class OwnerThreadTests(unittest.TestCase):
    def foreign_denied(self, operation):
        outcomes = []

        def attempt():
            try:
                operation()
            except BaseException as exc:
                outcomes.append(exc)
            else:
                outcomes.append(None)

        worker = threading.Thread(target=attempt)
        worker.start()
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(outcomes), 1)
        self.assertIsInstance(outcomes[0], JobDenied)

    def test_foreign_assignment_and_adoption_do_not_consume_slot(self):
        for adopt in (False, True):
            with self.subTest(adopt=adopt):
                api = Mock()
                api.active.return_value = 1
                contains = Mock(return_value=True)
                job = _Job(api, 10)
                operation = (lambda: job.adopt_created_member(20, contains=contains)) if adopt else (
                    lambda: job.assign_suspended(20))
                self.foreign_denied(operation)
                self.assertEqual(api.mock_calls, [])
                contains.assert_not_called()
                operation()
                self.assertEqual(job.active(), 1)
                job.close()

    def test_foreign_query_terminate_and_close_do_not_touch_handle(self):
        api = Mock()
        api.active.return_value = 0
        job = _Job(api, 10)
        job.assign_suspended(20)
        api.reset_mock()
        for operation in (job.active, job.terminate, job.close):
            with self.subTest(operation=operation.__name__):
                self.foreign_denied(operation)
                self.assertEqual(api.mock_calls, [])
        job.terminate()
        api.reset_mock()
        self.foreign_denied(lambda: job.wait_empty(100))
        self.assertEqual(api.mock_calls, [])
        job.wait_empty(100)
        job.close()
        api.close.assert_called_once_with(10)

    def test_foreign_exit_binding_and_observation_do_not_consume_or_claim_drain(self):
        api = Mock()
        api.active.return_value = 1
        job = _Job(api, 10)
        job.adopt_created_member(20, contains=lambda *_: True)
        exited = Mock(return_value=True)
        self.foreign_denied(lambda: job._bind_exit_observer(20, exited=exited))
        observe = job._bind_exit_observer(20, exited=exited)
        job.terminate()
        api.active.return_value = 0
        api.reset_mock()
        self.foreign_denied(lambda: job.confirm_created_exit(20, exited=exited))
        self.foreign_denied(observe)
        exited.assert_not_called()
        self.assertEqual(api.mock_calls, [])
        self.assertTrue(observe())
        job.close()
