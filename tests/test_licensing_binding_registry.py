"""Registry integration for pending-only Scout bindings."""
from copy import deepcopy
from datetime import date
import unittest

from nexus_exchange.licensing import empty, import_candidates, project, review, stage_scout, validate
from test_licensing_binding import candidate, queue


class LicensingBindingRegistryTests(unittest.TestCase):
    def test_pending_projection_roundtrip_and_manual_review_denied(self):
        row = candidate()
        state = stage_scout(empty(), row, queue(row), 'owner-llc', confirmed=True)
        bound = state['opportunities'][0]
        view = project(state, date(2026, 12, 4))
        self.assertEqual(view['opportunities'][0]['scout'], bound['scout'])
        self.assertEqual(view['opportunities'][0]['status'], 'REVIEW_REQUIRED')
        self.assertFalse(view['external_authority'])
        self.assertEqual(stage_scout(state, row, queue(row), 'owner-llc', confirmed=True), state)
        with self.assertRaises(ValueError):
            review(state, 'opportunities', bound['id'], date(2026, 12, 4), 'a'*64, confirmed=True)
        altered = deepcopy(state)
        altered['opportunities'][0]['requirements'] = []
        with self.assertRaises(ValueError):
            validate(altered)

    def test_manual_collision_and_forged_binding_rejected(self):
        row = candidate()
        state = stage_scout(empty(), row, queue(row), 'owner-llc', confirmed=True)
        manual = {k: v for k, v in state['opportunities'][0].items()
                  if k in ('id', 'entity', 'title', 'source', 'requirements')}
        manifest = dict(version=1, credentials=[], opportunities=[manual])
        with self.assertRaises(ValueError):
            import_candidates(state, manifest)
        prior = import_candidates(empty(), manifest)
        with self.assertRaises(ValueError):
            stage_scout(prior, row, queue(row), 'owner-llc', confirmed=True)
        manifest['opportunities'][0]['scout'] = state['opportunities'][0]['scout']
        with self.assertRaises(ValueError):
            import_candidates(empty(), manifest)

    def test_explicit_consent_and_monotonic_replacement(self):
        row = candidate()
        with self.assertRaises(ValueError):
            stage_scout(empty(), row, queue(row), 'owner-llc', confirmed=1)
        old = stage_scout(empty(), row, queue(row), 'owner-llc', confirmed=True)
        changed = dict(row, observation_sha256='c'*64)
        with self.assertRaises(ValueError):
            stage_scout(old, changed, queue(changed), 'owner-llc', confirmed=True)
        newer = dict(changed, retrieved_at='2026-12-04T00:30:00+00:00')
        state = stage_scout(old, newer, queue(newer), 'owner-llc', confirmed=True)
        self.assertEqual(len(state['opportunities']), 1)
        self.assertEqual(state['opportunities'][0]['scout']['observation_sha256'], 'c'*64)
        with self.assertRaises(ValueError):
            stage_scout(state, row, queue(row), 'owner-llc', confirmed=True)
