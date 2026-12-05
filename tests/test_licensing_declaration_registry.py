from copy import deepcopy
from datetime import date
import unittest

from nexus_exchange.licensing import empty, stage_scout, declare_scout, validate, project, review
from test_licensing_binding import candidate, queue
from test_licensing_declaration import INPUT


class DeclarationRegistryTests(unittest.TestCase):
    def setUp(self):
        self.row = candidate()
        self.state = stage_scout(empty(), self.row, queue(self.row), 'owner-llc', confirmed=True)
        self.identifier = self.state['opportunities'][0]['id']

    def declare(self, state=None, row=None, confirmed=True):
        row = self.row if row is None else row
        return declare_scout(self.state if state is None else state, self.identifier,
                             row, queue(row), INPUT, 'd'*64, confirmed=confirmed)

    def test_pending_only_and_exact_refresh_preserves_declaration(self):
        updated = self.declare()
        validate(updated)
        self.assertNotIn('declaration', self.state['opportunities'][0])
        self.assertEqual(stage_scout(updated, self.row, queue(self.row), 'owner-llc', confirmed=True), updated)
        view = project(updated, date(2026, 12, 4))
        lead = view['opportunities'][0]
        self.assertEqual(lead['status'], 'REVIEW_REQUIRED')
        self.assertEqual(lead['requirements'], [])
        self.assertEqual(lead['declaration']['requirements'], INPUT['requirements'])
        self.assertFalse(view['external_authority'])
        with self.assertRaises(ValueError):
            review(updated, 'opportunities', self.identifier, date(2026, 12, 4), 'a'*64, confirmed=True)

    def test_source_change_invalidates_declaration(self):
        updated = self.declare()
        newer = dict(self.row, observation_sha256='c'*64, retrieved_at='2026-12-04T00:30:00+00:00')
        with self.assertRaises(ValueError):
            self.declare(updated, newer)
        refreshed = stage_scout(updated, newer, queue(newer), 'owner-llc', confirmed=True)
        self.assertNotIn('declaration', refreshed['opportunities'][0])
        self.assertEqual(self.declare(refreshed, newer)['opportunities'][0]['declaration']['observation_sha256'], 'c'*64)

    def test_explicit_consent_and_forgery_rejected(self):
        with self.assertRaises(ValueError):
            self.declare(confirmed=1)
        updated = self.declare()
        corrupt = deepcopy(updated)
        corrupt['opportunities'][0]['declaration']['observation_sha256'] = 'e'*64
        with self.assertRaises(ValueError):
            validate(corrupt)
        with self.assertRaises(ValueError):
            self.declare(row=dict(self.row, title='Changed'))


if __name__ == '__main__':
    unittest.main()
