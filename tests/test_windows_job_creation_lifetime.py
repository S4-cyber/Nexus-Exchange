"""Do not query a consumed native job handle during creation admission."""
import unittest
from unittest.mock import Mock, call

from nexus_exchange.windows_worker_job import JobDenied, _Job


class CreationLifetimeTests(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.api.active.return_value = 1
        self.job = _Job(self.api, 10)
        self.contains = Mock(return_value=True)

    def assert_denied(self):
        with self.assertRaisesRegex(JobDenied, 'JOB_CREATION_DENIED'):
            self.job.adopt_created_member(20, contains=self.contains)
        self.assertFalse(self.job._assigned)
        self.assertIsNone(self.job._created_process)
        with self.assertRaisesRegex(JobDenied, 'JOB_ASSIGN_DENIED'):
            self.job.adopt_created_member(20, contains=self.contains)
        self.api.close.assert_called_once_with(10)

    def test_membership_closes_before_count(self):
        def contains(*_):
            self.job.close()
            return True
        self.contains.side_effect = contains
        self.assert_denied()
        self.api.active.assert_not_called()
        self.contains.assert_called_once_with(10, 20)

    def test_count_closes_before_second_membership(self):
        def active(*_):
            self.job.close()
            return 1
        self.api.active.side_effect = active
        self.assert_denied()
        self.contains.assert_called_once_with(10, 20)
        self.api.active.assert_called_once_with(10)

    def test_swallowed_ambiguous_close_stops_queries(self):
        self.api.close.side_effect = OSError('private detail')

        def contains(*_):
            try:
                self.job.close()
            except JobDenied:
                pass
            return True
        self.contains.side_effect = contains
        self.assert_denied()
        self.api.active.assert_not_called()
        self.contains.assert_called_once_with(10, 20)

    def test_final_membership_closure_denies_admission(self):
        def contains(*_):
            if self.contains.call_count == 2:
                self.job.close()
            return True
        self.contains.side_effect = contains
        self.assert_denied()
        self.assertEqual(self.contains.call_args_list, [call(10, 20), call(10, 20)])
        self.api.active.assert_called_once_with(10)

    def test_valid_admission_retains_query_order(self):
        events = Mock()
        events.attach_mock(self.contains, 'contains')
        events.attach_mock(self.api.active, 'active')
        self.job.adopt_created_member(20, contains=self.contains)
        self.assertTrue(self.job._assigned)
        self.assertEqual(self.job._created_process, 20)
        self.assertEqual(events.mock_calls, [call.contains(10, 20), call.active(10),
                                            call.contains(10, 20)])
        self.api.close.assert_not_called()
