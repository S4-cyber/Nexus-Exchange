import unittest
from copy import deepcopy

from nexus_exchange.licensing_demand import summarize_proposals


REQ = dict(category='transport', jurisdiction='us', qualification='broker-authority')
OTHER = dict(category='legal', jurisdiction='ca', qualification='example-qualification')
KEY = ('transport', 'us', 'broker-authority')
OTHER_KEY = ('legal', 'ca', 'example-qualification')


def row(identifier, entity, requirements):
    return dict(id=identifier, entity=entity, scout={},
                declaration=dict(requirements=requirements))


class ProposalDemandTests(unittest.TestCase):
    def test_proposals_create_groups_without_authority(self):
        result = summarize_proposals([row('a', 'entity-a', [REQ])], set())
        self.assertEqual(result['categories'], ['transport'])
        self.assertEqual(result['by_lead']['a']['proposed_requirements'], [KEY])
        self.assertEqual(result['by_lead']['a']['proposed_uncovered'], [KEY])
        self.assertEqual(result['groups'], [dict(requirement=KEY, proposed_scopes=1, uncovered_scopes=1)])

    def test_entity_scope_and_multiple_requirements(self):
        rows = [row('a', 'entity-a', [REQ, OTHER]), row('b', 'entity-b', [REQ])]
        result = summarize_proposals(rows, {('entity-a', KEY), ('entity-b', OTHER_KEY)})
        self.assertEqual(result['by_lead']['a']['proposed_uncovered'], [OTHER_KEY])
        self.assertEqual(result['by_lead']['b']['proposed_uncovered'], [KEY])
        self.assertEqual(result['groups'], [dict(requirement=KEY, proposed_scopes=2, uncovered_scopes=1),
                                           dict(requirement=OTHER_KEY, proposed_scopes=1, uncovered_scopes=1)])

    def test_sort_uncovered_first_and_stable_tie_break(self):
        rows = [row('a', 'entity-a', [REQ, OTHER]), row('b', 'entity-b', [OTHER])]
        active = {('entity-a', KEY)}
        expected = [dict(requirement=OTHER_KEY, proposed_scopes=2, uncovered_scopes=2),
                    dict(requirement=KEY, proposed_scopes=1, uncovered_scopes=0)]
        self.assertEqual(summarize_proposals(rows, active)['groups'], expected)
        self.assertEqual(summarize_proposals(list(reversed(rows)), active)['groups'], expected)

    def test_manual_and_unproposed_rows_excluded(self):
        rows = [dict(id='manual', entity='a', requirements=[REQ]),
                dict(id='pending', entity='b', scout={})]
        self.assertEqual(summarize_proposals(rows, set()), dict(categories=[], by_lead={}, groups=[]))

    def test_projection_does_not_mutate_or_expose_entity(self):
        rows = [row('a', 'private-entity', [REQ])]
        original = deepcopy(rows)
        result = summarize_proposals(rows, set())
        self.assertEqual(rows, original)
        self.assertNotIn('private-entity', repr(result))
        self.assertNotIn('external_authority', repr(result))

    def test_credential_change_recomputes_gap(self):
        rows = [row('a', 'entity-a', [REQ])]
        self.assertEqual(summarize_proposals(rows, {('entity-a', KEY)})['groups'][0]['uncovered_scopes'], 0)
        self.assertEqual(summarize_proposals(rows, set())['groups'][0]['uncovered_scopes'], 1)


if __name__ == '__main__':
    unittest.main()
