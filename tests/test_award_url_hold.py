"""Declared source and URL must not independently bypass award holds."""
from datetime import datetime, timezone, timedelta
import unittest

from nexus_exchange.council_screen import screen
from nexus_exchange.scout import normalize

NOW = datetime(2026, 12, 7, tzinfo=timezone.utc)


def opportunity(source, url):
    return normalize(dict(source=source, external_id="synthetic", title="Fixture",
        source_url=url, retrieved_at=NOW.isoformat(),
        deadline=(NOW+timedelta(days=2)).isoformat(), currency="USD", amount="100"))


class AwardURLHoldTests(unittest.TestCase):
    def test_provider_display_aliases(self):
        for source in ("USAspending.gov", "WWW.USASPENDING.GOV", "usaspending.gov."):
            with self.subTest(source=source):
                row = screen(opportunity(source, "https://example.org/fixture"), now=NOW)
                self.assertEqual(row.reasons, ("CONTRACTOR_INTELLIGENCE_ONLY",))
                self.assertFalse(row.eligible_for_review)

    def test_conflicting_declared_source_cannot_lift_official_host_hold(self):
        for url in ("https://www.usaspending.gov/award/SYNTHETIC",
                    "https://api.usaspending.gov:443/api/v2/awards/SYNTHETIC",
                    "https://USASPENDING.GOV./award/SYNTHETIC"):
            with self.subTest(url=url):
                row = screen(opportunity("sam", url), now=NOW)
                self.assertEqual(row.reasons, ("CONTRACTOR_INTELLIGENCE_ONLY",))
                self.assertFalse(row.eligible_for_review)

    def test_hostname_boundary_and_path_are_not_substring_matches(self):
        for url in ("https://usaspending.gov.example.org/award",
                    "https://notusaspending.gov/award",
                    "https://example.org/usaspending.gov?ref=www.usaspending.gov"):
            with self.subTest(url=url):
                self.assertTrue(screen(opportunity("example", url), now=NOW).eligible_for_review)

    def test_dual_indicators_emit_one_reason_and_preserve_identity(self):
        op = opportunity("USAspending", "https://www.usaspending.gov/award/SYNTHETIC")
        self.assertEqual(screen(op, now=NOW).reasons, ("CONTRACTOR_INTELLIGENCE_ONLY",))
        self.assertEqual(op.source, "USAspending")
        self.assertEqual(op.source_url, "https://www.usaspending.gov/award/SYNTHETIC")
