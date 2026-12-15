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
        self.assertIn('100 title matches', detail)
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
