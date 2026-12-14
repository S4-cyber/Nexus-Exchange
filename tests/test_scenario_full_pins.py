"""A full scenario pin covers assumptions as well as observation and parties."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import patch

from nexus_exchange import scenario_import as scenarios
from test_scenario_party_pins import NOW, KEY, PIN, party
from test_economics import terms

V4 = 'nexus-deal-scenario-v4'


def manifest():
    data = dict(format=V4, opportunity_key=KEY,
        retrieved_at=NOW.isoformat(), archive_observation_sha256=PIN,
        buyer=party('buyer'), supplier=party('supplier'),
        classifications=[dict(scheme='CPV', code='30200000')],
        region='US-CA', terms=terms())
    data['counterparty_assertions_sha256'] = scenarios.counterparty_assertions_sha256(
        data['buyer'], data['supplier'], opportunity_key=KEY,
        archive_observation_sha256=PIN)
    return data


def pin(data):
    return scenarios.scenario_assertions_sha256(data)


class FullScenarioPinTests(unittest.TestCase):
    def test_member_order_independent_and_text_exact(self):
        data = manifest()
        expected = pin(data)
        self.assertEqual(len(expected), 64)
        reordered = dict(reversed(list(data.items())))
        reordered['terms'] = dict(reversed(list(data['terms'].items())))
        self.assertEqual(pin(reordered), expected)
        changed = copy.deepcopy(data)
        changed['terms']['fee_if_collected'] += '0'
        self.assertNotEqual(pin(changed), expected)

    def test_invalid_schema_and_non_json_types(self):
        data = manifest()
        for key, value in [('format', 'nexus-deal-scenario-v3'),
                           ('region', None), ('terms', {'fee': 10}),
                           ('classifications', ()), ('archive_observation_sha256', True),
                           ('counterparty_assertions_sha256', 'x' * 64)]:
            with self.subTest(key=key, value=value):
                altered = dict(data, **{key: value})
                with self.assertRaises(ValueError):
                    pin(altered)
        for altered in (dict(data, extra='x'), dict(data, scenario_assertions_sha256='a' * 64)):
            with self.assertRaises(ValueError):
                pin(altered)
        with self.assertRaises(ValueError):
            pin(dict(data, region='x' * (scenarios.MAX_BYTES + 1)))

    def test_assumption_mutations_rejected_before_archive(self):
        original = manifest()
        original['scenario_assertions_sha256'] = pin(original)
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(scenarios, 'OpportunityArchive') as archive, \
                patch.object(scenarios, 'assess_deal') as assess:
            path = Path(directory) / 'scenario.json'
            for field in original['terms']:
                with self.subTest(term=field):
                    altered = copy.deepcopy(original)
                    altered['terms'][field] += '1'
                    path.write_text(json.dumps(altered), encoding='utf-8')
                    with self.assertRaisesRegex(ValueError, 'scenario assertions fingerprint changed'):
                        scenarios.evaluate_scenario(path, path, now=NOW, halted=False)
            for key, value in [('region', 'US-NY'), ('retrieved_at', '2026-11-24T11:00:00+00:00'),
                               ('classifications', [dict(scheme='CPV', code='99999999')]),
                               ('counterparty_assertions_sha256', 'c' * 64)]:
                with self.subTest(scope=key):
                    path.write_text(json.dumps(dict(original, **{key: value})), encoding='utf-8')
                    with self.assertRaisesRegex(ValueError, 'scenario assertions fingerprint changed'):
                        scenarios.evaluate_scenario(path, path, now=NOW, halted=False)
            for invalid in (None, True, 'A' * 64, 'a' * 63):
                path.write_text(json.dumps(dict(original, scenario_assertions_sha256=invalid)), encoding='utf-8')
                with self.assertRaises(ValueError):
                    scenarios.evaluate_scenario(path, path, now=NOW, halted=False)
            archive.open_read_only.assert_not_called()
            assess.assert_not_called()

    def test_success_and_revalidation_with_substituted_storage(self):
        @dataclass
        class OpportunityFixture:
            retrieved_at: object

        @dataclass
        class ObservationFixture:
            opportunity: OpportunityFixture

        @dataclass
        class AssessmentFixture:
            external_authority: bool = False

        data = manifest()
        data['scenario_assertions_sha256'] = pin(data)
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(scenarios, 'OpportunityArchive') as storage, \
                patch.object(scenarios, 'assess_deal', return_value=AssessmentFixture()) as assess:
            path = Path(directory) / 'scenario.json'
            path.write_text(json.dumps(data), encoding='utf-8')
            archive = storage.open_read_only.return_value.__enter__.return_value
            archive.history_for.return_value = [SimpleNamespace(
                observation=ObservationFixture(OpportunityFixture(NOW)))]
            archive.match_latest_observation.return_value = PIN
            report = scenarios.evaluate_scenario(path, path, now=NOW, halted=False)
            self.assertEqual(report['format'], 'nexus-deal-report-v4')
            self.assertEqual(report['scenario_assertions_sha256'], data['scenario_assertions_sha256'])
            self.assertFalse(report['assessment']['external_authority'])
            assess.assert_called_once()
            archive.match_latest_observation.return_value = 'c' * 64
            with self.assertRaisesRegex(ValueError, 'archive observation fingerprint changed'):
                scenarios.evaluate_scenario(path, path, now=NOW, halted=False)
            assess.assert_called_once()
            storage.reset_mock()
            data.pop('scenario_assertions_sha256')
            data['supplier']['capacity'] = '9999'
            data['scenario_assertions_sha256'] = pin(data)
            path.write_text(json.dumps(data), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'counterparty assertions fingerprint changed'):
                scenarios.evaluate_scenario(path, path, now=NOW, halted=False)
            storage.open_read_only.assert_not_called()
            assess.assert_called_once()

    def test_halt_precedes_manifest_access(self):
        with patch.object(scenarios, 'OpportunityArchive') as archive:
            with self.assertRaises(PermissionError):
                scenarios.evaluate_scenario('missing.json', 'missing.db', halted=True, now=NOW)
            archive.open_read_only.assert_not_called()


class FullScenarioPinIntegrationTests(unittest.TestCase):
    def test_real_archive_and_changed_assumptions(self):
        from nexus_exchange.opportunity_archive import OpportunityArchive
        from test_scenario_archive_scope import observation

        with tempfile.TemporaryDirectory() as directory:
            archive_path = Path(directory) / 'archive.sqlite3'
            path = Path(directory) / 'scenario.json'
            item = observation()
            with OpportunityArchive(archive_path) as archive:
                archive.record([item])
                observation_pin = archive.match_latest_observation(item, now=NOW)
            data = manifest()
            data.update(opportunity_key=item.opportunity.key,
                        archive_observation_sha256=observation_pin)
            data['counterparty_assertions_sha256'] = scenarios.counterparty_assertions_sha256(
                data['buyer'], data['supplier'], opportunity_key=data['opportunity_key'],
                archive_observation_sha256=observation_pin)
            data['scenario_assertions_sha256'] = pin(data)
            path.write_text(json.dumps(data), encoding='utf-8')
            report = scenarios.evaluate_scenario(path, archive_path, halted=False, now=NOW)
            self.assertEqual(report['format'], 'nexus-deal-report-v4')
            self.assertEqual(report['scenario_assertions_sha256'], data['scenario_assertions_sha256'])
            self.assertEqual(report['counterparty_assertions_sha256'], data['counterparty_assertions_sha256'])
            self.assertEqual(report['archive_observation_sha256'], observation_pin)
            self.assertFalse(report['assessment']['external_authority'])
            data['terms']['fee_if_collected'] = '9999'
            path.write_text(json.dumps(data), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'scenario assertions fingerprint changed'):
                scenarios.evaluate_scenario(path, archive_path, halted=False, now=NOW)
            # Re-pinning is explicit and still not authorization.
            data.pop('scenario_assertions_sha256')
            data['scenario_assertions_sha256'] = pin(data)
            path.write_text(json.dumps(data), encoding='utf-8')
            report = scenarios.evaluate_scenario(path, archive_path, halted=False, now=NOW)
            self.assertFalse(report['assessment']['external_authority'])
