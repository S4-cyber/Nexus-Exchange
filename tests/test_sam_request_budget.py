"""Owned SAM response fixtures for the bounded automatic request budget."""
from datetime import datetime, timedelta, timezone
import json
import unittest
from unittest.mock import Mock, patch

from nexus_exchange.sam_search import Query, SearchError, search, PAGE_SIZE, MAX_REQUESTS

NOW = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)
KEY = 'synthetic-fixture-key'
QUERY = Query(NOW.date()-timedelta(days=30), NOW.date(), 'software', 'o')


def page(total, offset=0):
    start = offset * PAGE_SIZE
    rows = [dict(noticeId=f'{i+1:032x}', title='Synthetic software service', type='Solicitation',
                 active='Yes', postedDate='2026-12-11', responseDeadLine='2026-12-31T12:00:00Z')
            for i in range(start, min(start+PAGE_SIZE, total))]
    return json.dumps(dict(totalRecords=total, limit=PAGE_SIZE, offset=offset,
                           opportunitiesData=rows)).encode()


class SamRequestBudgetTests(unittest.TestCase):
    def setUp(self):
        pacing = patch('nexus_exchange.sam_search.sleep')
        pacing.start()
        self.addCleanup(pacing.stop)

    def run_search(self, transport, **kwargs):
        options = dict(approved=True, halt_check=lambda: False, clock=lambda: NOW, transport=transport)
        options.update(kwargs)
        return search(QUERY, KEY, **options)

    def test_automatic_one_page_marks_incomplete_and_preserves_review_holds(self):
        transport = Mock(return_value=(200, page(100)))
        result = self.run_search(transport, request_limit=1)
        transport.assert_called_once()
        self.assertEqual(result['requests'], 1)
        self.assertEqual(result['returned'], PAGE_SIZE)
        self.assertEqual(result['reported_total'], 100)
        self.assertTrue(result['truncated'])
        self.assertTrue(all(row['external_authority'] is False and row['execution_eligible'] is False
                            for row in result['leads']))
        self.assertNotIn(KEY, json.dumps(result))

    def test_automatic_no_retry_on_provider_failure(self):
        for status in (429, 503, 401):
            transport = Mock(return_value=(status, b''))
            with self.subTest(status=status), self.assertRaises(SearchError):
                self.run_search(transport, request_limit=1)
            transport.assert_called_once()

    def test_manual_default_preserves_pagination(self):
        transport = Mock(side_effect=[(200, page(26)), (200, page(26, 1))])
        result = self.run_search(transport)
        self.assertEqual(transport.call_count, 2)
        self.assertEqual(result['returned'], 26)
        self.assertFalse(result['truncated'])

    def test_invalid_limits_and_halt_do_not_call_transport(self):
        for limit in (None, True, 0, MAX_REQUESTS+1, '1'):
            transport = Mock()
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                self.run_search(transport, request_limit=limit)
            transport.assert_not_called()
        transport = Mock()
        with self.assertRaises(PermissionError):
            self.run_search(transport, request_limit=1, halt_check=lambda: True)
        transport.assert_not_called()
