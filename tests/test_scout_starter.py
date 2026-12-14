"""Fixed discovery defaults; these are search hints, never owner authority."""
from datetime import datetime, timedelta, timezone
import unittest
from nexus_exchange.discovery_phrases import (PUBLIC_SOURCES, CPV_PREFIXES, CANADA_TITLE_TERMS,
    starter_profile, starter_cpv, fts_window, cf_window, canada_title_match, _search_words)


class ScoutStarterTests(unittest.TestCase):
    def test_fresh_defaults_do_not_assert_availability_or_budget(self):
        first = starter_profile()
        self.assertEqual(set(first['sources']), set(PUBLIC_SOURCES))
        self.assertEqual(first['cpv'], list(CPV_PREFIXES))
        self.assertEqual(first['hours_per_week'], 0)
        self.assertEqual(first['budget'], '0')
        first['cpv'].clear()
        self.assertEqual(starter_profile()['cpv'], list(CPV_PREFIXES))

    def test_cpv_rotates_and_respects_saved_prefixes(self):
        now = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)
        self.assertEqual({starter_cpv(now), starter_cpv(now+timedelta(hours=1))}, set(CPV_PREFIXES))
        self.assertEqual(starter_cpv(now, ['72310000']), '72310000')
        with self.assertRaises(ValueError):
            starter_cpv(now, ['72*'])

    def test_weekend_windows_reach_friday_without_future_dates(self):
        for day in (12, 13, 14):
            now = datetime(2026, 12, day, 12, 34, 56, 987654, tzinfo=timezone.utc)
            start, end = cf_window(now)
            self.assertEqual(start, datetime(2026, 12, 11, tzinfo=timezone.utc))
            self.assertEqual(end-start, timedelta(days=1))
            self.assertLessEqual(end, now)
            start, end = fts_window(now)
            self.assertLessEqual(start, datetime(2026, 12, 11, 12, 34, 56, tzinfo=timezone.utc))
            self.assertLessEqual(end, now)
            self.assertLessEqual(end-start, timedelta(days=3))

    def test_weekday_window_is_bounded_to_one_day(self):
        now = datetime(2026, 12, 15, 12, 34, 56, 123456, tzinfo=timezone.utc)
        for window in (cf_window, fts_window):
            start, end = window(now)
            self.assertEqual(end-start, timedelta(days=1))
            self.assertEqual(end.microsecond, 0)
            self.assertLessEqual(end, now)
            with self.assertRaises(ValueError):
                window(now.replace(tzinfo=None))

    def test_canada_matches_varied_titles_without_duplicate_queries(self):
        for english, french in (('Software support', ''), ('Data processing services', ''),
                                ('Records digitization', ''), ('', 'Gestion des données'),
                                ('Document conversion', ''), ('Database support', '')):
            with self.subTest(english=english, french=french):
                self.assertTrue(canada_title_match(english, french))
        self.assertFalse(canada_title_match('Road resurfacing', ''))
        self.assertLessEqual(len(CANADA_TITLE_TERMS), 24)
        self.assertEqual(len(set(CANADA_TITLE_TERMS)), len(CANADA_TITLE_TERMS))
        self.assertEqual(len({_search_words(term) for term in CANADA_TITLE_TERMS}), len(CANADA_TITLE_TERMS))
        self.assertTrue(canada_title_match('', 'Réconciliation'))
