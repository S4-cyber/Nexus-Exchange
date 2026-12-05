"""Exercise hypothetical bundle calculations against the real local registry."""
from copy import deepcopy
import json
from datetime import date
import unittest

from nexus_exchange.licensing import empty, stage_scout, declare_scout, import_candidates, review, deactivate
from nexus_exchange.licensing_acquisition import estimate_registry_bundle
from nexus_exchange.licensing_scenario import evaluate_current_scenario
from test_licensing_acquisition import A, B, plan

NOW = date(2026, 12, 4)


def proposal(state, entity, key, requirements):
    row = dict(source='sam', key=key * 64, observation_sha256='b' * 64,
               title='Owned synthetic notice', source_url='https://example.invalid/notice',
               retrieved_at='2026-12-04T00:00:00+00:00',
               blockers=['HISTORICAL_OBSERVATION_REVALIDATION_REQUIRED'], requirements=None,
               status='REVIEW_REQUIRED', execution_eligible=False, external_authority=False)
    queue = dict(format='nexus-licensing-scout-queue-v1', evaluated_at='2026-12-04T01:00:00+00:00',
                 returned=1, candidates=[row], external_authority=False)
    state = stage_scout(state, row, queue, entity, confirmed=True)
    identifier = next(r['id'] for r in state['opportunities'] if r['entity'] == entity and r['scout']['key'] == row['key'])
    proposed = [dict(zip(('category', 'jurisdiction', 'qualification'), requirement)) for requirement in requirements]
    return declare_scout(state, identifier, row, queue,
                         dict(requirements=proposed, source='https://example.invalid/rule'),
                         'c' * 64, confirmed=True)


def credential(entity):
    return dict(id='fixture-credential', entity=entity, category=A[0], jurisdiction=A[1],
                qualification=A[2], reference='SYNTHETIC-ONLY', source='https://example.invalid/issuer',
                starts='2026-01-01', expires='2027-01-01')


class AcquisitionRegistryTests(unittest.TestCase):
    def test_entity_selection_excludes_other_candidates_and_credentials(self):
        state = proposal(proposal(empty(), 'entity-a', 'a', [A, B]), 'entity-b', 'b', [A])
        state = import_candidates(state, dict(version=1, opportunities=[], credentials=[credential('entity-b')]))
        state = review(state, 'credentials', 'fixture-credential', NOW, 'd' * 64, confirmed=True)
        before = deepcopy(state)
        view = estimate_registry_bundle(state, 'entity-a', NOW, [plan(A)], halted=False)
        self.assertEqual(view['scope_count'], 1)
        self.assertEqual(view['partially_matched_scopes'], 1)
        self.assertEqual(view['newly_fully_matched_scopes'], 0)
        self.assertEqual(view['remaining_unmatched_scopes'], 1)
        self.assertNotIn('entity-a', repr(view))
        self.assertNotIn('SYNTHETIC-ONLY', repr(view))
        self.assertEqual(state, before)
        other = estimate_registry_bundle(state, 'entity-b', NOW, [], halted=False)
        self.assertEqual(other['already_matched_scopes'], 1)

    def test_rechecks_expiry_and_deactivation(self):
        state = proposal(empty(), 'entity-a', 'a', [A, B])
        state = import_candidates(state, dict(version=1, opportunities=[], credentials=[credential('entity-a')]))
        state = review(state, 'credentials', 'fixture-credential', NOW, 'd' * 64, confirmed=True)
        self.assertEqual(estimate_registry_bundle(state, 'entity-a', NOW, [plan(B)], halted=False)['newly_fully_matched_scopes'], 1)
        self.assertEqual(estimate_registry_bundle(state, 'entity-a', date(2027, 1, 1), [plan(B)], halted=False)['partially_matched_scopes'], 1)
        inactive = deactivate(state, 'fixture-credential')
        self.assertEqual(estimate_registry_bundle(inactive, 'entity-a', NOW, [plan(B)], halted=False)['partially_matched_scopes'], 1)
        self.assertFalse(estimate_registry_bundle(inactive, 'entity-a', NOW, [plan(B)], halted=False)['external_authority'])

    def test_manifest_snapshot_uses_real_registry_without_mutation(self):
        state = proposal(proposal(empty(), 'entity-a', 'a', [A, B]), 'entity-b', 'b', [A])
        before = deepcopy(state)
        raw = json.dumps(dict(version=1, entity='entity-a', acquisitions=[plan(A), plan(B)])).encode()
        entity, day, result = evaluate_current_scenario(raw, lambda: deepcopy(state), lambda: NOW, lambda: True)
        self.assertEqual((entity, day), ('entity-a', NOW))
        self.assertEqual(result['scope_count'], 1)
        self.assertEqual(result['newly_fully_matched_scopes'], 1)
        self.assertEqual(result['first_year_usd_cents'], 30000)
        self.assertIs(result['external_authority'], False)
        self.assertEqual(state, before)

    def test_bad_scope_halt_and_corrupt_registry_denied(self):
        state = proposal(empty(), 'entity-a', 'a', [A])
        for bad in ('other-entity', '', True):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                estimate_registry_bundle(state, bad, NOW, [], halted=False)
        with self.assertRaises(PermissionError):
            estimate_registry_bundle(state, 'entity-a', NOW, [], halted=True)
        corrupt = deepcopy(state)
        corrupt['opportunities'][0]['requirements'] = []
        with self.assertRaises(ValueError):
            estimate_registry_bundle(corrupt, 'entity-a', NOW, [], halted=False)


if __name__ == '__main__':
    unittest.main()
