"""Owned synthetic observations: incomplete collection must not outrank a complete one."""
import unittest

from nexus_exchange.owner_profile import assess_profile, rank_history


PROFILE = dict(mode="genesis", budget="0", hours_per_week=20,
               sources=["sam", "usaspending"], naics=["541519"], cpv=[],
               keywords=["software"])


def observation(**changes):
    return dict(dict(source="sam", title="Software service", blockers=[],
                     research_candidate_at_collection=True, collection_truncated=False,
                     reported_codes=[dict(scheme="NAICS", code="541519")], todo=[]),
                **changes)


class CollectionScopeTests(unittest.TestCase):
    def test_complete_classification_match_retains_priority(self):
        fit = assess_profile(PROFILE, observation())
        self.assertEqual((fit['priority'], fit['reason']), (0, 'DECLARED_CLASSIFICATION_MATCH'))
        self.assertIs(fit['external_authority'], False)
        self.assertIs(fit['execution_eligible'], False)

    def test_truncated_collection_held_even_with_classification_match(self):
        fit = assess_profile(PROFILE, observation(collection_truncated=True))
        self.assertEqual((fit['priority'], fit['reason']), (4, 'REFRESH_OR_BLOCKED'))
        self.assertTrue(fit['matched_codes'])
        self.assertIs(fit['external_authority'], False)

    def test_unknown_or_malformed_collection_flags_held(self):
        for field, values in (("research_candidate_at_collection", (None, 1, "true", [])),
                              ("collection_truncated", (None, 0, "false", []))):
            for value in values:
                with self.subTest(field=field, value=value):
                    fit = assess_profile(PROFILE, observation(**{field: value}))
                    self.assertEqual(fit['reason'], 'REFRESH_OR_BLOCKED')
            with self.subTest(missing=field):
                lead = observation()
                del lead[field]
                self.assertEqual(assess_profile(PROFILE, lead)['reason'], 'REFRESH_OR_BLOCKED')

    def test_rank_places_complete_observation_ahead_of_truncated_match(self):
        partial = observation(collection_truncated=True)
        complete = observation(reported_codes=[])
        rows = rank_history(PROFILE, [partial, complete])
        self.assertEqual([row['collection_truncated'] for row in rows], [False, True])
        self.assertTrue(all(row['profile_fit']['execution_eligible'] is False for row in rows))

    def test_existing_holds_preserved(self):
        for lead in (observation(research_candidate_at_collection=False),
                     observation(blockers=['OBSERVATION_STALE'])):
            self.assertEqual(assess_profile(PROFILE, lead)['reason'], 'REFRESH_OR_BLOCKED')
        award = observation(source='usaspending', reported_codes=[], collection_truncated=True)
        self.assertEqual(assess_profile(PROFILE, award)['reason'], 'CONTRACTOR_INTELLIGENCE_ONLY')
