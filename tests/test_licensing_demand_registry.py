"""Real registry projection regressions for proposed, not verified, demand."""
from datetime import date
import unittest

from nexus_exchange.licensing import (empty, stage_scout, declare_scout, import_candidates,
                                      review, deactivate, project)
from test_licensing_demand import REQ, KEY


NOW = date(2026, 12, 4)


def notice(**changes):
    result = dict(source='sam', key='a' * 64, observation_sha256='b' * 64,
                  title='Owned synthetic notice', source_url='https://example.invalid/notice',
                  retrieved_at='2026-12-04T00:00:00+00:00',
                  blockers=['HISTORICAL_OBSERVATION_REVALIDATION_REQUIRED'],
                  requirements=None, status='REVIEW_REQUIRED',
                  execution_eligible=False, external_authority=False)
    result.update(changes)
    return result


def queue(row):
    return dict(format='nexus-licensing-scout-queue-v1',
                evaluated_at='2026-12-04T01:00:00+00:00', returned=1,
                candidates=[row], external_authority=False)


def propose(state, entity, row):
    state = stage_scout(state, row, queue(row), entity, confirmed=True)
    identifier = next(r['id'] for r in state['opportunities'] if r['entity'] == entity)
    return declare_scout(state, identifier, row, queue(row),
                         dict(requirements=[REQ], source='https://example.invalid/rule'),
                         'c' * 64, confirmed=True)


class ProposalRegistryTests(unittest.TestCase):
    def test_pending_groups_and_no_promotion(self):
        state = propose(empty(), 'fixture-a', notice())
        view = project(state, NOW)
        self.assertIn('transport', view['categories'])
        self.assertEqual(view['proposal_demand'], [dict(requirement=KEY, proposed_scopes=1, uncovered_scopes=1)])
        lead = view['opportunities'][0]
        self.assertEqual(lead['proposed_requirements'], [KEY])
        self.assertEqual(lead['requirements'], [])
        self.assertEqual(lead['status'], 'REVIEW_REQUIRED')
        self.assertFalse(view['external_authority'])
        self.assertEqual(project(state, NOW, halted=True)['opportunities'][0]['status'], 'PAUSED')

    def test_exact_scope_current_review_and_deactivation(self):
        state = propose(propose(empty(), 'fixture-a', notice()), 'fixture-b', notice())
        credential = dict(id='fixture-credential', entity='fixture-a', **REQ,
                          reference='SYNTHETIC-ONLY', source='https://example.invalid/issuer',
                          starts='2026-01-01', expires='2027-01-01')
        state = import_candidates(state, dict(version=1, credentials=[credential], opportunities=[]))
        self.assertEqual(project(state, NOW)['proposal_demand'][0]['uncovered_scopes'], 2)
        state = review(state, 'credentials', credential['id'], NOW, 'd' * 64, confirmed=True)
        view = project(state, NOW)
        self.assertEqual(view['proposal_demand'][0]['uncovered_scopes'], 1)
        self.assertTrue(all(r['status'] == 'REVIEW_REQUIRED' for r in view['opportunities']))
        self.assertNotIn('SYNTHETIC-ONLY', repr(view))
        self.assertEqual(project(state, date(2027, 1, 1))['proposal_demand'][0]['uncovered_scopes'], 2)
        state = deactivate(state, credential['id'])
        self.assertEqual(project(state, NOW)['proposal_demand'][0]['uncovered_scopes'], 2)

    def test_replaced_observation_removes_proposal_demand(self):
        state = propose(empty(), 'fixture-a', notice())
        newer = notice(observation_sha256='e' * 64, retrieved_at='2026-12-04T00:30:00+00:00')
        state = stage_scout(state, newer, queue(newer), 'fixture-a', confirmed=True)
        view = project(state, NOW)
        self.assertEqual(view['proposal_demand'], [])
        self.assertNotIn('transport', view['categories'])
        self.assertNotIn('proposed_requirements', view['opportunities'][0])


if __name__ == '__main__':
    unittest.main()
