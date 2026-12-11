"""Contract regressions for exact observation pins before economics evaluation."""
import json
import tempfile
import unittest
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

from nexus_exchange.scenario_import import evaluate_scenario

NOW = datetime(2026, 11, 24, 12, tzinfo=timezone.utc)
PIN = 'a' * 64
V2 = 'nexus-deal-scenario-v2'


@dataclass
class OpportunityFixture:
    retrieved_at: datetime


@dataclass
class ObservationFixture:
    opportunity: OpportunityFixture


@dataclass
class AssessmentFixture:
    external_authority: bool = False


class ScenarioPinTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'scenario.json'
        self.archive_path = Path(directory.name) / 'archive.sqlite3'
        self.data = dict(format=V2, opportunity_key='b' * 64,
            retrieved_at=NOW.isoformat(), archive_observation_sha256=PIN,
            buyer={}, supplier={}, classifications=[], region='US-CA', terms={})
        self.observation = ObservationFixture(OpportunityFixture(NOW))
        self.archive = MagicMock()
        self.archive.history_for.return_value = [SimpleNamespace(observation=self.observation)]
        self.archive.match_latest_observation.return_value = PIN
        self.archive.__enter__.return_value = self.archive
        self.storage = self.enter_patch('OpportunityArchive')
        self.storage.open_read_only.return_value = self.archive
        self.storage.return_value = self.archive
        self.assess = self.enter_patch('assess_deal')
        self.assess.return_value = AssessmentFixture()

    def enter_patch(self, name):
        patcher = patch('nexus_exchange.scenario_import.' + name)
        value = patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def evaluate(self):
        self.path.write_text(json.dumps(self.data), encoding='utf-8')
        return evaluate_scenario(self.path, self.archive_path, now=NOW, halted=False)

    def test_exact_pin_read_only_and_report(self):
        report = self.evaluate()
        self.storage.assert_not_called()
        self.storage.open_read_only.assert_called_once_with(self.archive_path)
        self.archive.match_latest_observation.assert_called_once_with(self.observation, now=NOW)
        self.assess.assert_called_once()
        self.assertEqual(report['format'], 'nexus-deal-report-v2')
        self.assertEqual(report['archive_observation_sha256'], PIN)
        self.assertFalse(report['assessment']['external_authority'])

    def test_changed_pin_denies_economics(self):
        self.archive.match_latest_observation.return_value = 'c' * 64
        with self.assertRaisesRegex(ValueError, 'observation fingerprint changed'):
            self.evaluate()
        self.assess.assert_not_called()

    def test_invalid_pin_denied_before_archive_access(self):
        for value in (None, True, 'A' * 64, 'a' * 63):
            with self.subTest(value=value):
                self.data['archive_observation_sha256'] = value
                with self.assertRaises(ValueError):
                    self.evaluate()
        self.data.pop('archive_observation_sha256')
        with self.assertRaises(ValueError):
            self.evaluate()
        self.storage.open_read_only.assert_not_called()
        self.storage.assert_not_called()
        self.assess.assert_not_called()

    def test_v1_keeps_legacy_report_shape_but_is_read_only(self):
        self.data['format'] = 'nexus-deal-scenario-v1'
        del self.data['archive_observation_sha256']
        report = self.evaluate()
        self.assertEqual(report['format'], 'nexus-deal-report-v1')
        self.assertNotIn('archive_observation_sha256', report)
        self.storage.assert_not_called()
        self.storage.open_read_only.assert_called_once_with(self.archive_path)
        self.archive.match_latest_observation.assert_not_called()

    def test_v1_rejects_pin_field_no_silent_downgrade(self):
        self.data['format'] = 'nexus-deal-scenario-v1'
        with self.assertRaises(ValueError):
            self.evaluate()
        self.storage.open_read_only.assert_not_called()
        self.assess.assert_not_called()
