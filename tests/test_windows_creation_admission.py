import unittest
from unittest.mock import Mock

from nexus_exchange.windows_creation_admission import CreationDenied, verify_created_member


class CreationAdmissionTests(unittest.TestCase):
    def test_exact_handles_and_single_active_member(self):
        contains, active = Mock(return_value=True), Mock(return_value=1)
        self.assertIsNone(verify_created_member(10, 20, contains=contains, active=active))
        self.assertEqual(contains.call_args_list, [unittest.mock.call(10, 20)] * 2)
        active.assert_called_once_with(10)

    def test_invalid_handles_do_not_query(self):
        for job, process in ((True, 20), (10, False), (0, 20), (10, -1), (None, 20)):
            contains, active = Mock(), Mock()
            with self.subTest(job=job, process=process), self.assertRaises(CreationDenied):
                verify_created_member(job, process, contains=contains, active=active)
            contains.assert_not_called()
            active.assert_not_called()

    def test_missing_membership_denies_without_count(self):
        for result in (False, 1, None, 'true'):
            active = Mock()
            with self.subTest(result=result), self.assertRaises(CreationDenied):
                verify_created_member(10, 20, contains=Mock(return_value=result), active=active)
            active.assert_not_called()

    def test_only_one_active_member(self):
        for result in (0, 2, True, -1, None):
            with self.subTest(result=result), self.assertRaises(CreationDenied):
                verify_created_member(10, 20, contains=Mock(return_value=True), active=Mock(return_value=result))

    def test_callback_errors_are_redacted(self):
        for contains, active in ((Mock(side_effect=OSError('private detail')), Mock()),
                                 (Mock(return_value=True), Mock(side_effect=OSError('private detail'))),
                                 (Mock(side_effect=CreationDenied('private detail')), Mock())):
            with self.assertRaisesRegex(CreationDenied, '^CREATION_QUERY_FAILED$'):
                verify_created_member(10, 20, contains=contains, active=active)

    def test_membership_rechecked_after_count(self):
        contains = Mock(side_effect=[True, False])
        with self.assertRaisesRegex(CreationDenied, '^CREATION_MEMBERSHIP_UNCONFIRMED$'):
            verify_created_member(10, 20, contains=contains, active=Mock(return_value=1))
        self.assertEqual(contains.call_count, 2)
