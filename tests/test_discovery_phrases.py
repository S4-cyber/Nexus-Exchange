import unittest
from datetime import datetime, timedelta, timezone

from nexus_exchange.discovery_phrases import (choose_phrase, phrases_for, valid_historical_phrase,
    canada_title_match, ted_starter_scope)


class DiscoveryPhraseTests(unittest.TestCase):
    def test_fixed_primary_and_alternate_phrases(self):
        cases = (
            ('csv_preserve_and_standardize_v2', 'csv sorting', 'csv standardization'),
            ('json_string_records_to_csv_v1', 'json to csv', 'json records to csv'),
            ('csv_column_quality_profile_v1', 'csv quality report', 'csv completeness report'),
            ('csv_key_reconciliation_v1', 'csv reconciliation', 'compare two csv files'),
            ('csv_exact_duplicate_summary_v1', 'csv duplicate summary', 'csv duplicate report'),
        )
        for capability, primary, alternate in cases:
            with self.subTest(capability=capability):
                self.assertEqual(phrases_for(capability), (primary, alternate))
                self.assertEqual(choose_phrase(capability), primary)
                self.assertEqual(choose_phrase(capability, alternate), alternate)
                self.assertTrue(valid_historical_phrase(capability, primary))
                self.assertTrue(valid_historical_phrase(capability, alternate))
                for value in ('arbitrary query', primary, '', True, [], 'CSV SORTING'):
                    with self.assertRaises(ValueError):
                        choose_phrase(capability, value)
                for other, _, other_alternate in cases:
                    if other != capability:
                        self.assertFalse(valid_historical_phrase(capability, other_alternate))
                        with self.assertRaises(ValueError):
                            choose_phrase(capability, other_alternate)

    def test_native_canada_title_normalization_and_broader_terms(self):
        for english, french in (("Data-migration services", ""), ("", "SOUTIEN ADMINISTRATIF"),
                                ("", "Saisie de donnees"), ("IT services", ""),
                                ("", "Systèmes d’information")):
            self.assertTrue(canada_title_match(english, french), (english, french))
        self.assertFalse(canada_title_match("Road repair", "Travaux routiers"))

    def test_ted_rotation_covers_each_date_band_and_classification(self):
        now = datetime(2026, 12, 13, 0, tzinfo=timezone.utc)
        prefixes = ["72", "79"]
        seen = set()
        for hour in range(10):
            stamp = now + timedelta(hours=hour)
            prefix, start, end = ted_starter_scope(stamp, prefixes)
            seen.add((prefix, (stamp.date()-end).days, (stamp.date()-start).days))
            self.assertLessEqual((end-start).days, 31)
        self.assertEqual(seen, {(p, a, b) for p in prefixes
            for a,b in ((0,6),(7,13),(14,20),(21,30),(31,60))})
        self.assertEqual(prefixes, ["72", "79"])

    def test_unknown_capability_and_bad_history(self):
        for capability in (None, [], 'unknown'):
            with self.assertRaises(ValueError):
                phrases_for(capability)
            self.assertFalse(valid_historical_phrase(capability, 'csv sorting'))
        for phrase in (None, [], True, 'arbitrary query'):
            self.assertFalse(valid_historical_phrase('csv_preserve_and_standardize_v2', phrase))
