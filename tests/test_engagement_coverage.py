"""Source coverage summaries use owned fixtures, never provider text or authority."""
import unittest
from nexus_exchange.engagement import source_coverage_detail, source_failure_detail
from nexus_exchange.sam_search import SearchError


class EngagementCoverageTests(unittest.TestCase):
    def report(self, count=3, **changes):
        result = dict(returned=count, leads=[{'research_candidate': i == 0} for i in range(count)],
                      truncated=False)
        result.update(changes)
        return result

    def test_candidates_held_and_saved_are_distinct(self):
        detail = source_coverage_detail('ted', self.report(reported_total=5), 2)
        self.assertIn('3 notices returned', detail)
        self.assertIn('1 research candidates at collection', detail)
        self.assertIn('2 held', detail)
        self.assertIn('2 observations saved', detail)
        self.assertIn('5 provider-reported matches', detail)
        self.assertNotIn('verified open', detail)

    def test_zero_results_are_not_market_wide_absence(self):
        detail = source_coverage_detail('uk_tender', self.report(0), 0)
        self.assertIn('0 notices returned', detail)
        self.assertIn('No notices in this search scope', detail)
        self.assertIn('not proof of no open opportunities', detail)

    def test_canada_scanned_matches_and_truncation(self):
        detail = source_coverage_detail('canada', self.report(source_row_count=2000,
            reported_total=100, truncated=True), 2)
        self.assertIn('2000 dataset rows scanned', detail)
        self.assertIn('100 matching dataset rows', detail)
        self.assertIn('match breakdown unavailable', detail)
        self.assertNotIn('title matches', detail)
        self.assertIn('Search capped; coverage incomplete', detail)
        self.assertNotIn('provider-reported matches', detail)

    def test_invalid_metadata_is_not_displayed_as_counts(self):
        for scanned, matched in ((True, 3), (2, 3), (20001, 4), (10, '4'), (10, -1)):
            with self.subTest(scanned=scanned, matched=matched):
                detail = source_coverage_detail('canada', self.report(source_row_count=scanned,
                    reported_total=matched), 2)
                self.assertNotIn('dataset rows scanned', detail)
                self.assertIn('3 notices returned', detail)
        self.assertNotIn('provider-reported matches',
            source_coverage_detail('ted', self.report(reported_total=True), 1))

    def test_inconsistent_return_counts_are_unavailable(self):
        for report in (None, {}, self.report(returned=True), self.report(returned=8),
                       self.report(leads=[None, {}, {}])):
            with self.subTest(report=report):
                self.assertEqual(source_coverage_detail('ted', report, 0), 'Notice counts unavailable.')
        self.assertEqual(source_coverage_detail('ted', self.report(), 4), 'Notice counts unavailable.')

    def test_unknown_candidate_states_are_not_counted_as_held(self):
        detail = source_coverage_detail('uk_contracts', self.report(leads=[
            {'research_candidate': True}, {}, {'research_candidate': 0}]), 0)
        self.assertIn('candidate/held counts unavailable', detail)
        self.assertNotIn('2 held', detail)

    def test_known_failures_are_distinguished(self):
        for code, expected in (
            ('TED_RATE_LIMIT_STOP', 'rate limit'), ('CF_LOCAL_COOLDOWN', 'cooldown'),
            ('CANADA_ACCESS_DENIED_STOP', 'access denied'), ('FTS_TRANSPORT_FAILURE', 'connection'),
            ('SAM_HTTP_FAILURE_401', 'authentication failed'), ('SAM_HTTP_FAILURE_403', 'access denied'),
            ('SAM_RATE_LIMIT_STOP', 'rate limit'),
            ('TED_HTTP_FAILURE', 'HTTP'), ('CF_RESPONSE_MEDIA', 'response validation'),
            ('CANADA_CSV_INVALID_OR_SCHEMA_CHANGED', 'response validation'),
            ('SAM_RESPONSE_TOO_LARGE', 'size limit'), ('SAM_NO_DATA_OR_NOT_FOUND', 'not found'),
            ('SAM_RESPONSE_CONTAINS_CREDENTIAL', 'protected data')):
            with self.subTest(code=code):
                self.assertIn(expected, source_failure_detail(SearchError(code)))

    def test_failure_text_is_not_copied_from_provider(self):
        for error in (SearchError('TED_RATE_LIMIT_STOP secret'), SearchError('private@example.invalid'),
                      OSError('private@example.invalid'), SearchError({'private': 'value'}),
                      SearchError('TED_HTTP_FAILURE', 'secret')):
            with self.subTest(error=error):
                self.assertEqual(source_failure_detail(error), 'Provider response could not be used.')

    def test_canada_legacy_or_invalid_breakdown_does_not_invent_title_matches(self):
        for breakdown in ({}, dict(title_match_count=1, description_only_match_count=4),
                          dict(title_match_count=True, description_only_match_count=2, general_match_count=2),
                          dict(title_match_count=1, description_only_match_count=2, general_match_count=1)):
            with self.subTest(breakdown=breakdown):
                detail = source_coverage_detail('canada', self.report(source_row_count=10,
                    reported_total=5, **breakdown))
                self.assertIn('5 matching dataset rows', detail)
                self.assertIn('match breakdown unavailable', detail)
                self.assertNotIn('title matches', detail)
                self.assertNotIn('reported-open tenders', detail)

    def test_valid_canada_breakdown_preserves_categories(self):
        detail = source_coverage_detail('canada', self.report(source_row_count=10,
            reported_total=5, title_match_count=1, description_only_match_count=2,
            general_match_count=2, truncated=True))
        for label in ('1 title matches', '2 description-only matches', '2 other reported-open tenders',
                      'Search capped; coverage incomplete'):
            self.assertIn(label, detail)
        self.assertNotIn('match breakdown unavailable', detail)

    def test_known_match_gap_is_incomplete_even_without_truncation_flag(self):
        for source, metadata in (('ted', {}), ('canada', {'source_row_count': 10})):
            for flag in (False, None, 'yes'):
                with self.subTest(source=source, flag=flag):
                    detail = source_coverage_detail(source, self.report(reported_total=5,
                        truncated=flag, **metadata))
                    self.assertIn('Match count exceeds returned notices; coverage incomplete', detail)
                    self.assertNotIn('Search capped', detail)

    def test_invalid_match_totals_do_not_create_gap(self):
        for source, metadata in (('ted', {'reported_total': True}),
                                 ('canada', {'source_row_count': 4, 'reported_total': 5})):
            detail = source_coverage_detail(source, self.report(**metadata))
            self.assertNotIn('Match count exceeds returned notices', detail)

    def test_equal_counts_do_not_imply_incomplete_or_market_wide_coverage(self):
        detail = source_coverage_detail('ted', self.report(reported_total=3))
        self.assertNotIn('coverage incomplete', detail)
        self.assertNotIn('coverage complete', detail)
