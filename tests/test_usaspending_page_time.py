"""Offline regression coverage for ordered USAspending retrieval provenance."""
import json
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import Mock, patch

from nexus_exchange.usaspending_search import PAGE_SIZE, SearchError, SpendingQuery, search


NOW = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)
QUERY = SpendingQuery("541511", date(2026, 11, 1), NOW.date())


def _page(number, start, count, more):
    records = [
        {"internal_id": i, "generated_internal_id": f"CONT_AWD_TEST{i}_9700_-NONE-_-NONE-",
         "Award ID": f"TEST{i}", "Recipient Name": "Synthetic contractor",
         "Recipient UEI": "ABC123DEF456", "Awarding Agency": "Synthetic agency",
         "Start Date": "2026-09-01", "End Date": "2027-09-01"}
        for i in range(start, start + count)
    ]
    return 200, json.dumps({"spending_level": "awards", "limit": PAGE_SIZE,
                            "results": records,
                            "page_metadata": {"page": number, "hasNext": more}}).encode("utf-8")


class SpendingPageTimeTests(unittest.TestCase):
    def _search(self, times):
        transport = Mock(side_effect=[_page(1, 1, PAGE_SIZE, True),
                                      _page(2, PAGE_SIZE + 1, 1, False)])
        with patch("nexus_exchange.usaspending_search.sleep"):
            return search(QUERY, approved=True, halt_check=lambda: False,
                          transport=transport, clock=Mock(side_effect=times))

    def test_later_page_cannot_predate_previous_page(self):
        with self.assertRaisesRegex(SearchError, "USASPENDING_RESPONSE_INVALID_OR_INCONSISTENT"):
            self._search([NOW, NOW + timedelta(seconds=10), NOW + timedelta(seconds=5)])

    def test_first_page_cannot_predate_query_start(self):
        with self.assertRaisesRegex(SearchError, "USASPENDING_RESPONSE_INVALID_OR_INCONSISTENT"):
            self._search([NOW, NOW - timedelta(seconds=1)])

    def test_equal_instants_in_different_offsets_are_valid(self):
        first = NOW + timedelta(seconds=10)
        second = first.astimezone(timezone(timedelta(hours=-8)))
        report = self._search([NOW, first, second])
        self.assertEqual(report["returned"], PAGE_SIZE + 1)
        self.assertEqual(len(report["page_sha256"]), 2)
        self.assertEqual({row["retrieved_at"] for row in report["leads"]}, {first.isoformat()})

    def test_increasing_page_times_are_preserved(self):
        first, second = NOW + timedelta(seconds=10), NOW + timedelta(seconds=11)
        report = self._search([NOW, first, second])
        self.assertEqual(report["returned"], PAGE_SIZE + 1)
        self.assertFalse(report["truncated"])
        by_id = {row["notice_id"]: row for row in report["leads"]}
        self.assertEqual(by_id["CONT_AWD_TEST1_9700_-NONE-_-NONE-"]["retrieved_at"], first.isoformat())
        self.assertEqual(by_id[f"CONT_AWD_TEST{PAGE_SIZE + 1}_9700_-NONE-_-NONE-"]["retrieved_at"], second.isoformat())
        self.assertTrue(all(row["execution_eligible"] is False and row["external_authority"] is False
                            for row in report["leads"]))
