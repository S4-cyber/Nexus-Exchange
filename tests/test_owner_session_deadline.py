from unittest import TestCase
from unittest.mock import patch
from nexus_exchange.owner_session_lifecycle import LIFETIME_NS, OwnerAdmission, OwnerSessionLifecycle


class OwnerSessionDeadlineTests(TestCase):
    def setUp(self):
        self.state = OwnerAdmission('a' * 32, 1, 4)
        self.stamp = 100
        self.reads = 0
        self.change_on_read = None
        self.delta = 0

    def admission(self):
        self.reads += 1
        if self.reads == self.change_on_read:
            self.stamp += self.delta
        return self.state

    def lifecycle(self):
        return OwnerSessionLifecycle(self.admission, clock=lambda: self.stamp)

    def test_start_rejects_expiry_during_final_read(self):
        lifecycle = self.lifecycle()
        self.change_on_read, self.delta = 2, LIFETIME_NS
        with self.assertRaises(PermissionError):
            lifecycle.start()
        self.assertIsNone(lifecycle.current())
        with self.assertRaises(PermissionError):
            lifecycle.start()

    def test_start_rejects_rollback_during_final_read(self):
        lifecycle = self.lifecycle()
        self.change_on_read, self.delta = 2, -1
        with self.assertRaises(PermissionError):
            lifecycle.start()
        self.assertIsNone(lifecycle.current())

    def test_current_rejects_expiry_during_final_read(self):
        lifecycle = self.lifecycle()
        lifecycle.start()
        self.stamp += LIFETIME_NS - 1
        self.change_on_read, self.delta = 4, 1
        self.assertIsNone(lifecycle.current())
        self.stamp = 100
        self.assertIsNone(lifecycle.current())

    def test_current_rejects_rollback_during_final_read(self):
        lifecycle = self.lifecycle()
        lifecycle.start()
        self.stamp += 10
        self.change_on_read, self.delta = 4, -1
        self.assertIsNone(lifecycle.current())
        self.stamp += 100
        self.assertIsNone(lifecycle.current())

    def test_successful_read_records_final_stamp_without_renewal(self):
        lifecycle = self.lifecycle()
        session = lifecycle.start()
        self.change_on_read, self.delta = 4, 10
        self.assertEqual(lifecycle.current(), session)
        self.stamp -= 1
        self.assertIsNone(lifecycle.current())

    def test_start_does_not_renew_after_slow_initial_read(self):
        lifecycle = self.lifecycle()
        self.change_on_read, self.delta = 1, LIFETIME_NS
        with self.assertRaises(PermissionError):
            lifecycle.start()
        self.assertIsNone(lifecycle.current())

    def test_slow_start_keeps_original_deadline(self):
        lifecycle = self.lifecycle()
        self.change_on_read, self.delta = 1, 10
        session = lifecycle.start()
        self.stamp = 100 + LIFETIME_NS - 1
        self.assertEqual(lifecycle.current(), session)
        self.stamp += 1
        self.assertIsNone(lifecycle.current())

    def test_bad_initial_clock_still_consumes_admission_attempt(self):
        def broken_clock():
            raise RuntimeError('synthetic clock fault')

        for clock in (lambda: -1, lambda: True, broken_clock):
            with self.subTest(clock=clock):
                self.reads = 0
                lifecycle = OwnerSessionLifecycle(self.admission, clock=clock)
                with self.assertRaises(PermissionError):
                    lifecycle.start()
                self.assertEqual(self.reads, 1)
                self.assertIsNone(lifecycle.current())
                with self.assertRaises(PermissionError):
                    lifecycle.start()
                self.assertEqual(self.reads, 1)

    def test_first_read_rollback_above_last_sample(self):
        lifecycle = self.lifecycle()
        lifecycle.start()
        self.stamp += 100
        self.change_on_read, self.delta = 3, -1
        self.assertIsNone(lifecycle.current())
        self.stamp += 100
        self.assertIsNone(lifecycle.current())

    def test_expired_at_entry_cannot_revive_during_first_read(self):
        lifecycle = self.lifecycle()
        lifecycle.start()
        self.stamp += LIFETIME_NS
        self.change_on_read, self.delta = 3, -1
        self.assertIsNone(lifecycle.current())
        self.assertEqual(self.reads, 2)
        self.stamp = 100
        self.assertIsNone(lifecycle.current())

    def test_first_read_reaches_deadline(self):
        lifecycle = self.lifecycle()
        lifecycle.start()
        self.stamp += LIFETIME_NS - 1
        self.change_on_read, self.delta = 3, 1
        self.assertIsNone(lifecycle.current())

    def test_first_read_forward_progress_does_not_renew(self):
        lifecycle = self.lifecycle()
        session = lifecycle.start()
        self.stamp += 10
        self.change_on_read, self.delta = 3, 1
        self.assertEqual(lifecycle.current(), session)
        self.stamp = 100 + LIFETIME_NS - 1
        self.assertEqual(lifecycle.current(), session)
        self.stamp += 1
        self.assertIsNone(lifecycle.current())

    def test_start_expired_first_read_stops_before_entropy(self):
        lifecycle = self.lifecycle()
        self.change_on_read, self.delta = 1, LIFETIME_NS
        def entropy(_):
            self.stamp = 100
            return 'b' * 32
        with patch('nexus_exchange.owner_session_lifecycle.token_hex', side_effect=entropy) as generate:
            with self.assertRaises(PermissionError):
                lifecycle.start()
            generate.assert_not_called()
        self.assertEqual(self.reads, 1)
        self.assertIsNone(lifecycle.current())
        with self.assertRaises(PermissionError):
            lifecycle.start()

    def test_start_rollback_after_first_read_stops_before_entropy(self):
        lifecycle = self.lifecycle()
        self.change_on_read, self.delta = 1, -1
        def entropy(_):
            self.stamp = 100
            return 'b' * 32
        with patch('nexus_exchange.owner_session_lifecycle.token_hex', side_effect=entropy) as generate:
            with self.assertRaises(PermissionError):
                lifecycle.start()
            generate.assert_not_called()
        self.assertEqual(self.reads, 1)
        self.assertIsNone(lifecycle.current())

    def test_start_entropy_expiry_stops_before_second_read(self):
        lifecycle = self.lifecycle()
        def entropy(_):
            self.stamp += LIFETIME_NS
            return 'b' * 32
        with patch('nexus_exchange.owner_session_lifecycle.token_hex', side_effect=entropy):
            with self.assertRaises(PermissionError):
                lifecycle.start()
        self.assertEqual(self.reads, 1)
        self.assertIsNone(lifecycle.current())

    def test_start_entropy_rollback_above_creation_stops_before_second_read(self):
        lifecycle = self.lifecycle()
        self.change_on_read, self.delta = 1, 10
        def entropy(_):
            self.stamp -= 1
            return 'b' * 32
        with patch('nexus_exchange.owner_session_lifecycle.token_hex', side_effect=entropy):
            with self.assertRaises(PermissionError):
                lifecycle.start()
        self.assertEqual(self.reads, 1)
        self.assertIsNone(lifecycle.current())

    def test_start_valid_progress_preserves_fixed_deadline(self):
        lifecycle = self.lifecycle()
        self.change_on_read, self.delta = 1, 10
        def entropy(_):
            self.stamp += 10
            return 'b' * 32
        with patch('nexus_exchange.owner_session_lifecycle.token_hex', side_effect=entropy):
            session = lifecycle.start()
        self.assertEqual(self.reads, 2)
        self.stamp = 100 + LIFETIME_NS - 1
        self.assertEqual(lifecycle.current(), session)
        self.stamp += 1
        self.assertIsNone(lifecycle.current())
