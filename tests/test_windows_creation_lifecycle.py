"""Integration of the existing creation verifier and lifecycle, no native calls."""
import unittest
from unittest.mock import Mock, call

from nexus_exchange.windows_worker_job import JobDenied, _Job


class CreationLifecycleTests(unittest.TestCase):
    def test_adoption_drains_without_reassignment(self):
        api = Mock()
        api.active.side_effect = [1, 0]
        contains = Mock(return_value=True)
        job = _Job(api, 10)
        job.adopt_created_member(20, contains=contains)
        self.assertEqual(contains.call_args_list, [call(10, 20)] * 2)
        with self.assertRaises(JobDenied):
            job.wait_empty(100)
        with self.assertRaises(JobDenied):
            job.assign_suspended(20)
        with self.assertRaises(JobDenied):
            job.adopt_created_member(20, contains=contains)
        job.terminate()
        job.wait_empty(100)
        job.close()
        self.assertEqual(api.mock_calls, [call.active(10), call.terminate(10),
                                          call.active(10), call.close(10)])

    def test_failed_observation_consumes_admission(self):
        for result in (False, None, 1):
            api = Mock()
            job = _Job(api, 10)
            contains = Mock(return_value=result)
            with self.subTest(result=result), self.assertRaisesRegex(JobDenied, '^JOB_CREATION_DENIED$'):
                job.adopt_created_member(20, contains=contains)
            for action in (lambda: job.assign_suspended(20),
                           lambda: job.adopt_created_member(20, contains=contains),
                           job.terminate, lambda: job.wait_empty(100)):
                with self.assertRaises(JobDenied):
                    action()
            job.close()
            self.assertEqual(api.mock_calls, [call.close(10)])

    def test_query_failure_is_redacted_and_no_fallback(self):
        api = Mock()
        api.active.side_effect = OSError('private detail')
        job = _Job(api, 10)
        with self.assertRaisesRegex(JobDenied, '^JOB_CREATION_DENIED$'):
            job.adopt_created_member(20, contains=Mock(return_value=True))
        with self.assertRaises(JobDenied):
            job.assign_suspended(20)
        api.assign.assert_not_called()
        api.terminate.assert_not_called()

    def test_invalid_process_handle_consumes_attempt(self):
        api, contains = Mock(), Mock()
        job = _Job(api, 10)
        with self.assertRaises(JobDenied):
            job.adopt_created_member(True, contains=contains)
        with self.assertRaises(JobDenied):
            job.assign_suspended(20)
        contains.assert_not_called()
        self.assertEqual(api.mock_calls, [])

    def test_legacy_assignment_cannot_be_reinterpreted(self):
        api, contains = Mock(), Mock()
        job = _Job(api, 10)
        job.assign_suspended(20)
        with self.assertRaises(JobDenied):
            job.adopt_created_member(20, contains=contains)
        contains.assert_not_called()
        api.assign.assert_called_once_with(10, 20)

    def test_closed_job_cannot_be_adopted(self):
        api, contains = Mock(), Mock()
        job = _Job(api, 10)
        job.close()
        with self.assertRaises(JobDenied):
            job.adopt_created_member(20, contains=contains)
        contains.assert_not_called()
        self.assertEqual(api.mock_calls, [call.close(10)])

    def test_reentrant_admission_denied(self):
        api = Mock()
        api.active.return_value = 1
        job = _Job(api, 10)
        def contains(j, p):
            with self.assertRaises(JobDenied):
                job.assign_suspended(p)
            return True
        job.adopt_created_member(20, contains=contains)
        api.assign.assert_not_called()

    def test_failed_second_membership_check_is_not_adoption(self):
        api = Mock()
        api.active.return_value = 1
        job = _Job(api, 10)
        with self.assertRaises(JobDenied):
            job.adopt_created_member(20, contains=Mock(side_effect=[True, False]))
        with self.assertRaises(JobDenied):
            job.terminate()
        api.terminate.assert_not_called()
