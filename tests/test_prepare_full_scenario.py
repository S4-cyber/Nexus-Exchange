"""Offline preparation uses the same V4 evaluation boundary as file import."""
import hashlib
import json
import tempfile
import unittest
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from nexus_exchange import scenario_import as si
from nexus_exchange.scout import normalize

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
PIN = 'a' * 64


def fixture():
    raw = dict(source='sam.gov', external_id='fixture-1', title='Fixture',
        source_url='https://sam.gov/opp/fixture', retrieved_at='2026-01-01T00:00:00Z',
        deadline='2026-02-01T00:00:00Z', currency='USD', amount='100')
    opportunity = normalize(raw)
    def party(role):
        return dict(scheme='UEI', identifier=role.upper(), name=role,
            roles=[role], classifications=[dict(scheme='NAICS', code='541511')],
            regions=['US'], currency='USD', capacity='100',
            source_url='https://example.org/' + role, observed_at=raw['retrieved_at'])
    terms = dict(currency='USD', fee_if_collected='25', upfront_cost='1',
        completion_cost='2', probability_completion='0.8',
        probability_collection_given_completion='0.9', exposure_limit='5',
        assumptions='Synthetic test only')
    declarations = dict(opportunity_key=opportunity.key, retrieved_at=raw['retrieved_at'],
        archive_observation_sha256=PIN, buyer=party('buyer'), supplier=party('supplier'),
        classifications=[dict(scheme='NAICS', code='541511')], region='US', terms=terms)
    return opportunity, declarations


@dataclass
class Observation:
    opportunity: object


class FakeArchive:
    def __init__(self, opportunity, pin=PIN):
        self.observation = Observation(opportunity)
        self.pin = pin
        self.reads = 0

    @contextmanager
    def open_read_only(self, path):
        yield self

    def history_for(self, key, *, now, limit):
        self.reads += 1
        return [SimpleNamespace(observation=self.observation)]

    def match_latest_observation(self, observation, *, now):
        return self.pin


class PreparationTests(unittest.TestCase):
    def test_prepared_bytes_round_trip_and_exact_economics(self):
        opportunity, declarations = fixture()
        archive = FakeArchive(opportunity)
        with patch.object(si, 'OpportunityArchive', archive), tempfile.TemporaryDirectory() as directory:
            raw, report = si.prepare_full_scenario(declarations, 'unused', halted=False, now=NOW)
            path = Path(directory) / 'scenario.json'
            path.write_bytes(raw)
            self.assertEqual(report, si.evaluate_scenario(path, 'unused', halted=False, now=NOW))
        self.assertEqual(report['format'], 'nexus-deal-report-v4')
        self.assertEqual(report['input_sha256'], hashlib.sha256(raw).hexdigest())
        self.assertFalse(report['assessment']['external_authority'])
        self.assertEqual(report['assessment']['expected_net'], '15.40')
        self.assertEqual(json.loads(raw)['archive_observation_sha256'], PIN)
        self.assertEqual(archive.reads, 2)

    def test_halt_and_malformed_inputs_before_archive(self):
        opportunity, declarations = fixture()
        archive = FakeArchive(opportunity)
        with patch.object(si, 'OpportunityArchive', archive):
            for halted in (None, True, 0):
                with self.assertRaises(PermissionError):
                    si.prepare_full_scenario(None, 'unused', halted=halted, now=NOW)
            for bad in (dict(declarations, format=si.FULL_PINNED_FORMAT),
                        dict(declarations, archive_observation_sha256='bad'),
                        dict(declarations, terms={'x': 1}),
                        dict(declarations, terms={'x': 'a' * si.MAX_BYTES})):
                with self.assertRaises(ValueError):
                    si.prepare_full_scenario(bad, 'unused', halted=False, now=NOW)
        self.assertEqual(archive.reads, 0)

    def test_archive_mismatch_never_repins(self):
        opportunity, declarations = fixture()
        with patch.object(si, 'OpportunityArchive', FakeArchive(opportunity, 'b' * 64)):
            with self.assertRaisesRegex(ValueError, 'fingerprint changed'):
                si.prepare_full_scenario(declarations, 'unused', halted=False, now=NOW)

    def test_held_candidate_is_reported_without_authority(self):
        opportunity, declarations = fixture()
        declarations['terms']['exposure_limit'] = '0'
        with patch.object(si, 'OpportunityArchive', FakeArchive(opportunity)):
            raw, report = si.prepare_full_scenario(declarations, 'unused', halted=False, now=NOW)
        self.assertFalse(report['assessment']['eligible_for_review'])
        self.assertFalse(report['assessment']['external_authority'])
        self.assertIn('EXPOSURE_LIMIT_EXCEEDED', report['assessment']['reasons'])
        self.assertEqual(json.loads(raw)['terms']['exposure_limit'], '0')


class PreparationArchiveIntegrationTests(unittest.TestCase):
    def test_real_archive_round_trip_is_read_only(self):
        from test_scenario_archive_scope import NOW as stamp, observation, party
        from test_economics import terms
        from nexus_exchange.opportunity_archive import OpportunityArchive

        with tempfile.TemporaryDirectory() as directory:
            archive_path = Path(directory) / 'archive.sqlite3'
            path = Path(directory) / 'scenario.json'
            item = observation()
            with OpportunityArchive(archive_path) as archive:
                archive.record([item])
                pin = archive.match_latest_observation(item, now=stamp)
            declarations = dict(opportunity_key=item.opportunity.key,
                retrieved_at=stamp.isoformat(), archive_observation_sha256=pin,
                buyer=party('buyer', 'b1'), supplier=party('supplier', 's1'),
                classifications=[dict(scheme='CPV', code='30200000')],
                region='US-CA', terms=terms())
            before = archive_path.read_bytes()
            raw, report = si.prepare_full_scenario(declarations, archive_path,
                                                   halted=False, now=stamp)
            path.write_bytes(raw)
            self.assertEqual(report, si.evaluate_scenario(path, archive_path,
                                                         halted=False, now=stamp))
            self.assertEqual(archive_path.read_bytes(), before)
            self.assertTrue(report['assessment']['eligible_for_review'])
            self.assertFalse(report['assessment']['external_authority'])
            missing = archive_path.with_name('missing.sqlite3')
            with self.assertRaises(ValueError):
                si.prepare_full_scenario(declarations, missing, halted=False, now=stamp)
            self.assertFalse(missing.exists())


    def test_selected_declarations_file_round_trip(self):
        from test_scenario_archive_scope import NOW as stamp, observation, party
        from test_economics import terms
        from nexus_exchange.opportunity_archive import OpportunityArchive

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive_path = root / 'archive.sqlite3'
            item = observation()
            with OpportunityArchive(archive_path) as archive:
                archive.record([item])
                pin = archive.match_latest_observation(item, now=stamp)
            declarations = dict(opportunity_key=item.opportunity.key,
                retrieved_at=stamp.isoformat(), archive_observation_sha256=pin,
                buyer=party('buyer', 'b1'), supplier=party('supplier', 's1'),
                classifications=[dict(scheme='CPV', code='30200000')],
                region='US-CA', terms=terms())
            path = root / 'declarations.json'
            path.write_text(json.dumps(declarations), encoding='utf-8')
            original = path.read_bytes()
            archive_before = archive_path.read_bytes()
            bundle = si.prepare_scenario_file(path, archive_path, halted=False, now=stamp)
            raw = bundle['manifest_json'].encode('ascii')
            prepared = root / 'prepared.json'
            from nexus_exchange.prepared_manifest import export_prepared_manifest
            export_prepared_manifest(prepared, bundle, halted=False)
            self.assertEqual(prepared.read_bytes(), raw)
            self.assertEqual(bundle['report'], si.evaluate_scenario(
                prepared, archive_path, halted=False, now=stamp))
            self.assertEqual(bundle['report']['input_sha256'], hashlib.sha256(raw).hexdigest())
            self.assertFalse(bundle['external_authority'])
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(archive_path.read_bytes(), archive_before)
