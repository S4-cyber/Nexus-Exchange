"""Calendar-day SAM renewal reminders do not establish provider validity."""
from datetime import date, timedelta
import unittest

from nexus_exchange.account_vault import sam_renewal_status

TODAY = date(2026, 12, 13)
KEY = 'synthetic-fixture-key'


class SamRenewalTests(unittest.TestCase):
    def record(self, age):
        return {'key': KEY, 'renewed_on': (TODAY-timedelta(days=age)).isoformat()}

    def test_missing_and_legacy_are_distinct(self):
        self.assertEqual(sam_renewal_status(None, TODAY)[0], 'missing')
        state, detail = sam_renewal_status({'key': KEY}, TODAY)
        self.assertEqual(state, 'unknown')
        self.assertIn('unknown', detail)
        self.assertNotIn(KEY, detail)

    def test_75_and_90_day_boundaries(self):
        for age, expected in ((0, 'current'), (74, 'current'), (75, 'warning'),
                              (89, 'warning'), (90, 'due'), (120, 'due')):
            with self.subTest(age=age):
                state, detail = sam_renewal_status(self.record(age), TODAY)
                self.assertEqual(state, expected)
                self.assertNotIn(KEY, detail)
                self.assertNotIn('valid key', detail)

    def test_warning_counts_calendar_days_remaining(self):
        self.assertIn('15 days', sam_renewal_status(self.record(75), TODAY)[1])
        self.assertIn('1 day', sam_renewal_status(self.record(89), TODAY)[1])

    def test_bad_metadata_is_not_echoed_or_assumed_fresh(self):
        for record in ({}, {'key': ''}, {'key': KEY, 'renewed_on': None},
                       {'key': KEY, 'renewed_on': KEY}, {'key': KEY, 'renewed_on': '2026-02-30'},
                       {'key': KEY, 'renewed_on': '20261213'}, self.record(-1), []):
            with self.subTest(record=record):
                state, detail = sam_renewal_status(record, TODAY)
                self.assertEqual(state, 'invalid')
                self.assertNotIn(KEY, detail)

    def test_status_does_not_mutate_saved_record(self):
        record = self.record(75)
        original = record.copy()
        sam_renewal_status(record, TODAY)
        self.assertEqual(record, original)
