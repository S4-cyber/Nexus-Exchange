"""Exact scoped counterparty assertions for opt-in scenario V3."""
import copy
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from dataclasses import dataclass

from nexus_exchange.scenario_import import evaluate_scenario

NOW = datetime(2026, 11, 24, 12, tzinfo=timezone.utc)
KEY = 'b' * 64
PIN = 'a' * 64
V3 = 'nexus-deal-scenario-v3'


def party(role):
    return dict(scheme='EXAMPLE', identifier=role, name='Synthetic ' + role,
        roles=[role], classifications=[dict(scheme='CPV', code='30200000')],
        regions=['US-CA'], currency='USD', capacity='2000',
        source_url='https://example.org/registry', observed_at=NOW.isoformat())


@dataclass
class OpportunityFixture:
    retrieved_at: datetime


@dataclass
class ObservationFixture:
    opportunity: OpportunityFixture


@dataclass
class AssessmentFixture:
    external_authority: bool = False


class ScenarioPartyPinTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'scenario.json'
        self.archive_path = Path(directory.name) / 'archive.sqlite3'
        self.data = dict(format=V3, opportunity_key=KEY,
            retrieved_at=NOW.isoformat(), archive_observation_sha256=PIN,
            buyer=party('buyer'), supplier=party('supplier'),
            classifications=[], region='US-CA', terms={})
        self.archive = MagicMock()
        self.archive.history_for.return_value = [SimpleNamespace(
            observation=ObservationFixture(OpportunityFixture(NOW)))]
        self.archive.match_latest_observation.return_value = PIN
        self.archive.__enter__.return_value = self.archive
        self.storage = self.enter_patch('OpportunityArchive')
        self.storage.open_read_only.return_value = self.archive
        self.assess = self.enter_patch('assess_deal')
        self.assess.return_value = AssessmentFixture()

    def enter_patch(self, name):
        patcher = patch('nexus_exchange.scenario_import.' + name)
        value = patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def pin(self):
        from nexus_exchange.scenario_import import counterparty_assertions_sha256
        return counterparty_assertions_sha256(self.data['buyer'], self.data['supplier'],
            opportunity_key=self.data['opportunity_key'],
            archive_observation_sha256=self.data['archive_observation_sha256'])

    def evaluate(self, halted=False):
        self.path.write_text(json.dumps(self.data), encoding='utf-8')
        return evaluate_scenario(self.path, self.archive_path, now=NOW, halted=halted)

    def test_v3_exact_pin_and_report(self):
        expected = self.pin()
        self.data['counterparty_assertions_sha256'] = expected
        report = self.evaluate()
        self.assertEqual(report['format'], 'nexus-deal-report-v3')
        self.assertEqual(report['counterparty_assertions_sha256'], expected)
        self.assertEqual(report['archive_observation_sha256'], PIN)
        self.assertFalse(report['assessment']['external_authority'])
        self.storage.open_read_only.assert_called_once()
        self.assess.assert_called_once()

    def test_changes_rejected_before_storage_or_economics(self):
        self.data['counterparty_assertions_sha256'] = self.pin()
        original = copy.deepcopy(self.data)
        for field, value in [('capacity', '9999'), ('source_url', 'https://example.org/other'),
                             ('observed_at', '2026-11-24T11:00:00+00:00'), ('identifier', 'other')]:
            with self.subTest(field=field):
                self.data = copy.deepcopy(original)
                self.data['supplier'][field] = value
                with self.assertRaisesRegex(ValueError, 'counterparty assertions fingerprint changed'):
                    self.evaluate()
        for field in ('opportunity_key', 'archive_observation_sha256'):
            with self.subTest(scope=field):
                self.data = copy.deepcopy(original)
                self.data[field] = 'c' * 64
                with self.assertRaisesRegex(ValueError, 'counterparty assertions fingerprint changed'):
                    self.evaluate()
        self.data = copy.deepcopy(original)
        self.data['buyer'], self.data['supplier'] = self.data['supplier'], self.data['buyer']
        with self.assertRaisesRegex(ValueError, 'counterparty assertions fingerprint changed'):
            self.evaluate()
        self.storage.open_read_only.assert_not_called()
        self.assess.assert_not_called()

    def test_missing_invalid_pin_and_downgrade_denied(self):
        for value in (None, True, 'A' * 64, 'a' * 63):
            with self.subTest(value=value):
                self.data['counterparty_assertions_sha256'] = value
                with self.assertRaises(ValueError):
                    self.evaluate()
        self.data.pop('counterparty_assertions_sha256')
        with self.assertRaises(ValueError):
            self.evaluate()
        self.data['counterparty_assertions_sha256'] = self.pin()
        self.data['format'] = 'nexus-deal-scenario-v2'
        with self.assertRaises(ValueError):
            self.evaluate()
        self.storage.open_read_only.assert_not_called()
        self.assess.assert_not_called()

    def test_object_member_order_not_significant(self):
        pin = self.pin()
        self.data['buyer'] = dict(reversed(list(self.data['buyer'].items())))
        self.assertEqual(pin, self.pin())

    def test_halt_precedes_access(self):
        with self.assertRaises(PermissionError):
            self.evaluate(halted=True)
        self.storage.open_read_only.assert_not_called()
        self.assess.assert_not_called()


class ScenarioPartyPinIntegrationTests(unittest.TestCase):
    def test_real_archive_atlas_and_economics(self):
        from nexus_exchange.opportunity_archive import OpportunityArchive
        from nexus_exchange.scenario_import import counterparty_assertions_sha256
        from test_scenario_archive_scope import observation
        from test_economics import terms

        with tempfile.TemporaryDirectory() as directory:
            archive_path = Path(directory) / 'archive.sqlite3'
            path = Path(directory) / 'scenario.json'
            item = observation()
            with OpportunityArchive(archive_path) as archive:
                archive.record([item])
                pin = archive.match_latest_observation(item, now=NOW)
            data = dict(format=V3, opportunity_key=item.opportunity.key,
                retrieved_at=NOW.isoformat(), archive_observation_sha256=pin,
                buyer=party('buyer'), supplier=party('supplier'),
                classifications=[dict(scheme='CPV', code='30200000')],
                region='US-CA', terms=terms())
            data['counterparty_assertions_sha256'] = counterparty_assertions_sha256(
                data['buyer'], data['supplier'], opportunity_key=data['opportunity_key'],
                archive_observation_sha256=pin)
            path.write_text(json.dumps(data), encoding='utf-8')
            report = evaluate_scenario(path, archive_path, now=NOW, halted=False)
            self.assertEqual(report['format'], 'nexus-deal-report-v3')
            self.assertEqual(report['counterparty_assertions_sha256'],
                             data['counterparty_assertions_sha256'])
            self.assertFalse(report['assessment']['external_authority'])
            data['buyer']['roles'] = ['supplier']
            path.write_text(json.dumps(data), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'counterparty assertions fingerprint changed'):
                evaluate_scenario(path, archive_path, now=NOW, halted=False)
