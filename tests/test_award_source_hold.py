"""Award intelligence must not qualify as a tender, even with attractive assumptions."""
from datetime import datetime, timezone, timedelta
import unittest

from nexus_exchange.council_screen import screen
from nexus_exchange.scout import normalize

NOW = datetime(2026, 12, 7, tzinfo=timezone.utc)


def award(source='usaspending', **changes):
    raw = dict(source=source, external_id='CONT_AWD_FIXTURE', title='Synthetic award',
               source_url='https://example.org/award', retrieved_at=NOW.isoformat(),
               deadline=(NOW + timedelta(days=7)).isoformat(), currency='USD', amount='1000')
    raw.update(changes)
    return normalize(raw)


class AwardSourceHoldTests(unittest.TestCase):
    def test_award_source_held_despite_complete_fields(self):
        for source in ('usaspending', 'USAspending', 'USASPENDING'):
            with self.subTest(source=source):
                result = screen(award(source), now=NOW)
                self.assertFalse(result.eligible_for_review)
                self.assertEqual(result.reasons, ('CONTRACTOR_INTELLIGENCE_ONLY',))

    def test_hold_preserves_other_reasons(self):
        result = screen(award(deadline=None, currency=None, amount=None,
                              retrieved_at=(NOW-timedelta(days=2)).isoformat()), now=NOW)
        self.assertEqual(set(result.reasons), {'CONTRACTOR_INTELLIGENCE_ONLY',
                                               'STALE_OBSERVATION', 'MISSING_DEADLINE', 'MISSING_VALUE'})

    def test_nonaward_fixture_still_reviewable(self):
        result = screen(award('example'), now=NOW)
        self.assertTrue(result.eligible_for_review)
        self.assertEqual(result.reasons, ())
