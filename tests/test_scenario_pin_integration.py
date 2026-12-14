"""Exact compiled archive pins and real SQLite read-only economics integration."""
import json
import tempfile
import unittest
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from test_scenario_archive_scope import NOW, observation, party
from test_economics import terms
from nexus_exchange.opportunity_archive import OpportunityArchive, _encode
from nexus_exchange.scenario_import import FORMAT, PINNED_FORMAT, evaluate_scenario


class ScenarioPinIntegrationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.archive_path = Path(directory.name) / 'archive.sqlite3'
        self.path = Path(directory.name) / 'scenario.json'
        self.item = observation()
        with OpportunityArchive(self.archive_path) as archive:
            archive.record([self.item])
            pin = archive.match_latest_observation(self.item, now=NOW)
        self.data = dict(format=PINNED_FORMAT, opportunity_key=self.item.opportunity.key,
            retrieved_at=NOW.isoformat(), archive_observation_sha256=pin,
            buyer=party('buyer', 'b1'), supplier=party('supplier', 's1'),
            classifications=[dict(scheme='CPV', code='30200000')], region='US-CA',
            terms=terms())

    def evaluate(self, now=NOW):
        self.path.write_text(json.dumps(self.data), encoding='utf-8')
        return evaluate_scenario(self.path, self.archive_path, now=now, halted=False)

    def test_real_archive_and_economics_read_only(self):
        before = self.archive_path.read_bytes()
        report = self.evaluate()
        self.assertEqual(report['archive_observation_sha256'], self.data['archive_observation_sha256'])
        self.assertTrue(report['assessment']['eligible_for_review'])
        self.assertFalse(report['assessment']['external_authority'])
        self.assertEqual(self.archive_path.read_bytes(), before)
        stale = self.evaluate(now=NOW + timedelta(days=2))
        self.assertFalse(stale['assessment']['eligible_for_review'])
        self.assertIn('OPPORTUNITY_STALE_OBSERVATION', stale['assessment']['reasons'])

    def test_same_time_canonical_payload_replacement_rejected(self):
        replacement = replace(self.item, opportunity=replace(self.item.opportunity,
                              title='Changed synthetic tender'))
        key, stamp, payload = _encode(replacement)
        with OpportunityArchive(self.archive_path) as archive:
            archive.db.execute('UPDATE main.observations_v1 SET payload=? WHERE opportunity_key=? AND retrieved_at=?',
                               (payload, key, stamp))
            self.assertNotEqual(archive.match_latest_observation(replacement, now=NOW),
                                self.data['archive_observation_sha256'])
        with patch('nexus_exchange.scenario_import.assess_deal') as assess:
            with self.assertRaisesRegex(ValueError, 'observation fingerprint changed'):
                self.evaluate()
            assess.assert_not_called()

    def test_superseded_pin_never_falls_back(self):
        later = NOW + timedelta(minutes=1)
        with OpportunityArchive(self.archive_path) as archive:
            archive.record([observation(later)])
        with self.assertRaisesRegex(ValueError, 'selected observation is absent or superseded'):
            self.evaluate(now=later)

    def test_missing_archive_never_created_in_either_format(self):
        self.archive_path = self.archive_path.with_name('missing.sqlite3')
        with self.assertRaises(ValueError):
            self.evaluate()
        self.assertFalse(self.archive_path.exists())
        self.data['format'] = FORMAT
        del self.data['archive_observation_sha256']
        with self.assertRaises(ValueError):
            self.evaluate()
        self.assertFalse(self.archive_path.exists())
