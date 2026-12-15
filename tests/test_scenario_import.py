import hashlib
import json
import tempfile
import unittest
from datetime import timedelta, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from test_atlas import NOW, CODE, REGION, party
from test_economics import terms
from nexus_exchange.pipeline import evaluate_snapshots
from nexus_exchange.scenario_reference_files import inspect_scenario_files
from nexus_exchange.opportunity_archive import OpportunityArchive
from nexus_exchange.scenario_import import (evaluate_scenario, FORMAT, MAX_BYTES,
    PINNED_FORMAT, inspect_scenario_references, prepare_full_scenario,
    inspect_prepared_scenario_references, prepare_scenario_file,
    inspect_scenario_report_references, inspect_mixed_scenario_references)

def observation(stamp=NOW):
    release=dict(ocid="ocds-example-1",id="compiled-1",date=(NOW-timedelta(days=1)).isoformat(),
        tender=dict(status="active",title="Synthetic tender",value=dict(amount=1000,currency="USD"),
            tenderPeriod=dict(endDate=(NOW+timedelta(days=7)).isoformat())))
    return evaluate_snapshots("test",[release],"https://example.org/source",stamp.isoformat(),
        now=stamp,halted=False)[0].observation

def manifest(item):
    return dict(format=FORMAT,opportunity_key=item.opportunity.key,
        retrieved_at=item.opportunity.retrieved_at.isoformat(),buyer=party("buyer","b1"),
        supplier=party("supplier","s1"),classifications=[dict(scheme=CODE[0],code=CODE[1])],
        region=REGION,terms=terms())

class ScenarioTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path=Path(self.directory.name)/"scenario.json"
        self.archive=Path(self.directory.name)/"archive.sqlite3"
        self.item=observation()
        with OpportunityArchive(self.archive) as archive:
            archive.record([self.item])

    def evaluate(self, data=None, **kwargs):
        raw=json.dumps(manifest(self.item) if data is None else data).encode()
        self.path.write_bytes(raw)
        return evaluate_scenario(self.path,self.archive,halted=False,now=kwargs.get("now",NOW))

    def test_report_roundtrip_and_digest(self):
        report=self.evaluate()
        self.assertEqual(report["input_sha256"],hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.assertEqual(report["observation"]["opportunity"]["key"],self.item.opportunity.key)
        self.assertEqual(Decimal(report["assessment"]["expected_net"]),Decimal("40"))
        self.assertTrue(report["assessment"]["eligible_for_review"])
        self.assertFalse(report["assessment"]["external_authority"])
        self.assertEqual(json.loads(json.dumps(report)),report)

    def test_stale_evidence_cannot_qualify(self):
        report=self.evaluate(now=NOW+timedelta(days=2))
        self.assertFalse(report["assessment"]["eligible_for_review"])
        self.assertIn("OPPORTUNITY_STALE_OBSERVATION",report["assessment"]["reasons"])

    def test_superseded_snapshot_rejected(self):
        with OpportunityArchive(self.archive) as archive:
            archive.record([observation(NOW+timedelta(minutes=1))])
        with self.assertRaises(ValueError):
            self.evaluate(now=NOW+timedelta(minutes=1))

    def test_unknown_key_and_invalid_time(self):
        for changed in (dict(opportunity_key="a"*64),dict(retrieved_at="not-a-time"),
                        dict(format="unknown"),dict(extra=True)):
            data=manifest(self.item)
            data.update(changed)
            with self.subTest(changed=changed),self.assertRaises(ValueError):
                self.evaluate(data)

    def test_halt_before_file_read(self):
        with patch("nexus_exchange.scenario_import.Path.open") as opened:
            with self.assertRaises(PermissionError):
                evaluate_scenario(self.path,self.archive,halted=None,now=NOW)
            opened.assert_not_called()

    def test_oversize_duplicate_and_nonfinite_input(self):
        good=json.dumps(manifest(self.item))
        for raw in (b" "*(MAX_BYTES+1),good.replace('"format":','"format":"duplicate","format":').encode(),
                    good.replace('"exposure_limit": "100"','"exposure_limit": NaN').encode()):
            self.path.write_bytes(raw)
            with self.assertRaises(ValueError):
                evaluate_scenario(self.path,self.archive,halted=False,now=NOW)

    def test_desktop_task_journal_and_export(self):
        from functools import partial
        from desktop import run_logged, export_report
        from nexus_exchange.event_store import EventStore
        from threading import Event
        self.path.write_text(json.dumps(manifest(self.item)),encoding="utf-8")
        events=EventStore(":memory:")
        try:
            work=partial(evaluate_scenario,self.path,self.archive,now=NOW)
            report=run_logged(events,work=work,target="Offline deal simulation")
            self.assertEqual(events.read()[-1]["state"],"succeeded")
            self.assertEqual(events.read()[-1]["target"],"Offline deal simulation")
            output=Path(self.directory.name)/"report.json"
            export_report(output,report)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8")),report)
            stop=Event()
            stop.set()
            with patch("nexus_exchange.scenario_import.Path.open") as opened:
                self.assertEqual(run_logged(events,stop,work=work,target="Offline deal simulation"),())
                opened.assert_not_called()
            self.assertEqual(events.read()[-1]["state"],"cancelled")
        finally:
            events.close()


    def reference_manifest(self):
        with OpportunityArchive.open_read_only(self.archive) as archive:
            pin = archive.match_latest_observation(self.item, now=NOW)
        return dict(manifest(self.item), format=PINNED_FORMAT, archive_observation_sha256=pin)

    def test_selected_reference_inspection_deduplicates_and_preserves_historical_pins(self):
        data = self.reference_manifest()
        raw = json.dumps(data).encode()
        equivalent = json.dumps(dict(data, retrieved_at=NOW.astimezone(timezone(-timedelta(hours=8))).isoformat())).encode()
        with OpportunityArchive(self.archive) as archive:
            archive.record([observation(NOW+timedelta(minutes=1))])
        before = self.archive.read_bytes()
        with OpportunityArchive.open_read_only(self.archive) as archive:
            result = inspect_scenario_references(archive.db, [raw, equivalent], halted=False)
            self.assertEqual(result, dict(manifests=2, unpinned_manifests=0, distinct_pins=1,
                matched=1, missing=0, mismatched=0, supplied_references_matched=True,
                reference_coverage_verified=False, removal_authorized=False))
        self.assertEqual(self.archive.read_bytes(), before)

    def test_selected_reference_inspection_reports_legacy_missing_and_mismatch(self):
        data = self.reference_manifest()
        bad = dict(data, archive_observation_sha256='0'*64)
        absent = dict(data, opportunity_key='f'*64)
        raw = [json.dumps(item).encode() for item in (manifest(self.item), bad, absent)]
        with OpportunityArchive.open_read_only(self.archive) as archive:
            result = inspect_scenario_references(archive.db, raw, halted=False)
            self.assertEqual(result, dict(manifests=3, unpinned_manifests=1, distinct_pins=2,
                matched=0, missing=1, mismatched=1, supplied_references_matched=False,
                reference_coverage_verified=False, removal_authorized=False))

    def test_selected_reference_inspection_rejects_conflicts_halt_and_bounds(self):
        data = self.reference_manifest()
        raw = json.dumps(data).encode()
        conflict = json.dumps(dict(data, archive_observation_sha256='0'*64)).encode()
        with OpportunityArchive.open_read_only(self.archive) as archive:
            with self.assertRaises(PermissionError):
                inspect_scenario_references(archive.db, None)
            with self.assertRaisesRegex(ValueError, 'conflicting'):
                inspect_scenario_references(archive.db, [raw, conflict], halted=False)
            for batch in ([], [raw]*33, [b' '*(MAX_BYTES+1)], [raw.decode()],
                          [b' '*MAX_BYTES]*9, [b'{"format":"x","format":"y"}']):
                with self.subTest(batch_type=type(batch)), self.assertRaises(ValueError):
                    inspect_scenario_references(archive.db, batch, halted=False)
        with OpportunityArchive(self.archive) as archive:
            with self.assertRaisesRegex(ValueError, 'snapshot'):
                inspect_scenario_references(archive.db, [raw], halted=False)

    def test_selected_full_reference_requires_unchanged_content_pins(self):
        declarations = self.reference_manifest()
        declarations.pop('format')
        raw, _ = prepare_full_scenario(declarations, self.archive, halted=False, now=NOW)
        altered = json.loads(raw)
        altered['region'] = 'US-NY'
        with OpportunityArchive.open_read_only(self.archive) as archive:
            self.assertTrue(inspect_scenario_references(archive.db, [raw], halted=False)
                ['supplied_references_matched'])
            with self.assertRaisesRegex(ValueError, 'scenario assertions fingerprint changed'):
                inspect_scenario_references(archive.db, [json.dumps(altered).encode()], halted=False)

    def prepared_reference_bundle(self):
        declarations = self.reference_manifest()
        declarations.pop('format')
        self.path.write_text(json.dumps(declarations), encoding='utf-8')
        return prepare_scenario_file(self.path, self.archive, halted=False, now=NOW)

    def test_prepared_bundle_reference_inspection_preserves_historical_pin(self):
        bundle = self.prepared_reference_bundle()
        raw = json.dumps(bundle).encode()
        with OpportunityArchive(self.archive) as archive:
            archive.record([observation(NOW+timedelta(minutes=1))])
        before = self.archive.read_bytes()
        with OpportunityArchive.open_read_only(self.archive) as archive:
            result = inspect_prepared_scenario_references(archive.db, [raw, raw], halted=False)
            self.assertEqual(result['bundles'], 2)
            self.assertEqual(result['distinct_pins'], 1)
            self.assertEqual(result['matched'], 1)
            self.assertTrue(result['supplied_references_matched'])
            for flag in ('reference_coverage_verified', 'removal_authorized',
                         'report_assessments_verified'):
                self.assertIs(result[flag], False)
        self.assertEqual(self.archive.read_bytes(), before)

    def test_prepared_bundle_rejects_report_reference_mismatch(self):
        bundle = self.prepared_reference_bundle()
        with OpportunityArchive.open_read_only(self.archive) as archive:
            for field in ('input_sha256', 'archive_observation_sha256',
                          'counterparty_assertions_sha256', 'scenario_assertions_sha256'):
                bad = json.loads(json.dumps(bundle))
                bad['report'][field] = 'f'*64
                with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'reference mismatch'):
                    inspect_prepared_scenario_references(archive.db, [json.dumps(bad).encode()], halted=False)

    def test_prepared_bundle_rejects_wrong_scope_and_authority(self):
        bundle = self.prepared_reference_bundle()
        with OpportunityArchive.open_read_only(self.archive) as archive:
            for field, value in (('key', 'f'*64),
                                 ('retrieved_at', (NOW+timedelta(minutes=1)).isoformat())):
                bad = json.loads(json.dumps(bundle))
                bad['report']['observation']['opportunity'][field] = value
                with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'scope mismatch'):
                    inspect_prepared_scenario_references(archive.db, [json.dumps(bad).encode()], halted=False)
            bad = json.loads(json.dumps(bundle))
            bad['report']['assessment']['external_authority'] = True
            with self.assertRaises(ValueError):
                inspect_prepared_scenario_references(archive.db, [json.dumps(bad).encode()], halted=False)

    def test_prepared_bundle_rejects_halt_bounds_and_duplicate_json(self):
        raw = json.dumps(self.prepared_reference_bundle()).encode()
        with OpportunityArchive.open_read_only(self.archive) as archive:
            with self.assertRaises(PermissionError):
                inspect_prepared_scenario_references(archive.db, None)
            for batch in ([], [raw]*9, [raw.decode()], [b' '* (8*MAX_BYTES+1)],
                          [b' '*(8*MAX_BYTES)]*3, [b'{"format":"a","format":"b"}']):
                with self.subTest(batch_type=type(batch)), self.assertRaises(ValueError):
                    inspect_prepared_scenario_references(archive.db, batch, halted=False)
        with OpportunityArchive(self.archive) as archive:
            with self.assertRaisesRegex(ValueError, 'snapshot'):
                inspect_prepared_scenario_references(archive.db, [raw], halted=False)

    def test_standalone_report_reference_versions_and_historical_match(self):
        legacy = self.evaluate()
        pinned = self.evaluate(self.reference_manifest())
        full = self.prepared_reference_bundle()['report']
        # V3 has the V2 archive and V3 party pins but no V4 scenario pin.
        party = dict(full, format='nexus-deal-report-v3')
        party.pop('scenario_assertions_sha256')
        with OpportunityArchive(self.archive) as archive:
            archive.record([observation(NOW+timedelta(minutes=1))])
        before = self.archive.read_bytes()
        with OpportunityArchive.open_read_only(self.archive) as archive:
            report = inspect_scenario_report_references(archive.db,
                [json.dumps(r).encode() for r in (legacy, pinned, party, full)], halted=False)
            self.assertEqual(report, dict(reports=4, unpinned_reports=1, distinct_pins=1,
                matched=1, missing=0, mismatched=0, supplied_references_matched=False,
                report_inputs_verified=False, report_assessments_verified=False,
                reference_coverage_verified=False, removal_authorized=False))
            equivalent = json.loads(json.dumps(full))
            equivalent['observation']['opportunity']['retrieved_at'] = (
                NOW.astimezone(timezone(-timedelta(hours=8))).isoformat())
            report = inspect_scenario_report_references(archive.db,
                [json.dumps(r).encode() for r in (full, equivalent)], halted=False)
            self.assertTrue(report['supplied_references_matched'])
            self.assertEqual(report['distinct_pins'], 1)
        self.assertEqual(self.archive.read_bytes(), before)

    def test_standalone_report_missing_mismatch_and_conflict(self):
        full = self.prepared_reference_bundle()['report']
        missing = json.loads(json.dumps(full))
        missing['observation']['opportunity']['key'] = 'f'*64
        mismatch = dict(full, archive_observation_sha256='0'*64)
        with OpportunityArchive.open_read_only(self.archive) as archive:
            result = inspect_scenario_report_references(archive.db,
                [json.dumps(r).encode() for r in (missing, mismatch)], halted=False)
            self.assertEqual((result['missing'], result['mismatched']), (1, 1))
            self.assertFalse(result['supplied_references_matched'])
            with self.assertRaisesRegex(ValueError, 'conflicting'):
                inspect_scenario_report_references(archive.db,
                    [json.dumps(r).encode() for r in (full, mismatch)], halted=False)

    def test_standalone_report_rejects_bad_schema_and_authority(self):
        full = self.prepared_reference_bundle()['report']
        with OpportunityArchive.open_read_only(self.archive) as archive:
            for field, value in (('input_sha256', 'x'), ('scope', 'live'),
                    ('scenario_assertions_sha256', None), ('evaluated_at', 'bad'),
                    ('assessment', {'external_authority': True}), ('format', 'unknown')):
                with self.subTest(field=field), self.assertRaises(ValueError):
                    inspect_scenario_report_references(archive.db,
                        [json.dumps(dict(full, **{field: value})).encode()], halted=False)

    def test_standalone_report_rejects_halt_bounds_and_duplicate_json(self):
        raw = json.dumps(self.prepared_reference_bundle()['report']).encode()
        with OpportunityArchive.open_read_only(self.archive) as archive:
            with self.assertRaises(PermissionError):
                inspect_scenario_report_references(archive.db, None)
            for batch in ([], [raw]*33, [raw.decode()], [b' '*(MAX_BYTES+1)],
                          [b' '*MAX_BYTES]*9, [b'{"format":"a","format":"b"}']):
                with self.subTest(batch_type=type(batch)), self.assertRaises(ValueError):
                    inspect_scenario_report_references(archive.db, batch, halted=False)
        with OpportunityArchive(self.archive) as archive:
            with self.assertRaisesRegex(ValueError, 'snapshot'):
                inspect_scenario_report_references(archive.db, [raw], halted=False)


    def test_mixed_reference_inventory_deduplicates_all_carriers(self):
        manifest_raw = json.dumps(self.reference_manifest()).encode()
        bundle = self.prepared_reference_bundle()
        standalone = json.loads(json.dumps(bundle['report']))
        standalone['observation']['opportunity']['retrieved_at'] = (
            NOW.astimezone(timezone(-timedelta(hours=8))).isoformat())
        with OpportunityArchive(self.archive) as archive:
            archive.record([observation(NOW+timedelta(minutes=1))])
        before = self.archive.read_bytes()
        with OpportunityArchive.open_read_only(self.archive) as archive:
            result = inspect_mixed_scenario_references(archive.db,
                manifests=[manifest_raw], bundles=[json.dumps(bundle).encode()],
                reports=[json.dumps(standalone).encode()], halted=False)
            self.assertEqual(result, dict(manifests=1, bundles=1, reports=1,
                unpinned_documents=0, distinct_pins=1, matched=1, missing=0,
                mismatched=0, supplied_references_matched=True,
                report_inputs_verified=False, report_assessments_verified=False,
                reference_coverage_verified=False, removal_authorized=False))
        self.assertEqual(self.archive.read_bytes(), before)

    def test_mixed_reference_conflicts_reject_before_lookup(self):
        manifest_raw = json.dumps(self.reference_manifest()).encode()
        bundle = self.prepared_reference_bundle()
        conflicting = dict(bundle['report'], archive_observation_sha256='0'*64)
        raw_report = json.dumps(conflicting).encode()
        with OpportunityArchive.open_read_only(self.archive) as archive:
            with patch('nexus_exchange.scenario_import.inspect_archive_pins') as lookup:
                for selection in (dict(manifests=[manifest_raw]),
                                  dict(bundles=[json.dumps(bundle).encode()])):
                    with self.subTest(selection=list(selection)), self.assertRaisesRegex(ValueError, 'conflicting'):
                        inspect_mixed_scenario_references(archive.db,
                            reports=[raw_report], halted=False, **selection)
                lookup.assert_not_called()

    def test_mixed_inventory_reports_legacy_missing_and_mismatch(self):
        legacy_report = self.evaluate()
        bad_manifest = dict(self.reference_manifest(), archive_observation_sha256='0'*64)
        missing_report = self.prepared_reference_bundle()['report']
        missing_report['observation']['opportunity']['key'] = 'f'*64
        with OpportunityArchive.open_read_only(self.archive) as archive:
            result = inspect_mixed_scenario_references(archive.db,
                manifests=[json.dumps(item).encode() for item in (manifest(self.item), bad_manifest)],
                reports=[json.dumps(item).encode() for item in (legacy_report, missing_report)],
                halted=False)
            self.assertEqual((result['unpinned_documents'], result['distinct_pins'],
                result['matched'], result['missing'], result['mismatched']), (2, 2, 0, 1, 1))
            self.assertFalse(result['supplied_references_matched'])
            self.assertFalse(result['reference_coverage_verified'])
            self.assertFalse(result['removal_authorized'])

    def test_mixed_reference_inventory_rejects_halt_aggregate_limits_and_bad_bundle(self):
        manifest_raw = json.dumps(self.reference_manifest()).encode()
        bundle = self.prepared_reference_bundle()
        report_raw = json.dumps(bundle['report']).encode()
        bundle['report']['input_sha256'] = '0'*64
        with OpportunityArchive.open_read_only(self.archive) as archive:
            with patch('nexus_exchange.scenario_import.inspect_archive_pins') as lookup:
                with self.assertRaises(PermissionError):
                    inspect_mixed_scenario_references(archive.db, manifests=None)
                for selection in ({}, dict(manifests=[manifest_raw]*17, reports=[report_raw]*16),
                        dict(manifests='invalid'), dict(reports=[None]),
                        dict(reports=[b' '*(MAX_BYTES+1)]), dict(bundles=[b' ']*9),
                        dict(bundles=[b' '*(8*MAX_BYTES)]*2, reports=[b' '])):
                    with self.subTest(selection=list(selection)), self.assertRaises(ValueError):
                        inspect_mixed_scenario_references(archive.db, halted=False, **selection)
                with self.assertRaisesRegex(ValueError, 'reference mismatch'):
                    inspect_mixed_scenario_references(archive.db, manifests=[manifest_raw],
                        bundles=[json.dumps(bundle).encode()], halted=False)
                lookup.assert_not_called()
        with OpportunityArchive(self.archive) as archive:
            with self.assertRaisesRegex(ValueError, 'snapshot'):
                inspect_mixed_scenario_references(archive.db, reports=[report_raw], halted=False)

    def test_selected_reference_files_match_mixed_historical_pins(self):
        data = self.reference_manifest()
        bundle = self.prepared_reference_bundle()
        folder = Path(self.directory.name)
        selected = [folder / name for name in ('pin.json', 'bundle.json', 'report.json')]
        for path, value in zip(selected, (data, bundle, bundle['report'])):
            path.write_text(json.dumps(value), encoding='utf-8')
        before = self.archive.read_bytes()
        result = inspect_scenario_files(selected, self.archive, halted=False)
        self.assertEqual((result['manifests'], result['bundles'], result['reports'],
                          result['distinct_pins'], result['matched']), (1, 1, 1, 1, 1))
        self.assertTrue(result['supplied_references_matched'])
        self.assertFalse(result['reference_coverage_verified'])
        self.assertFalse(result['removal_authorized'])
        self.assertEqual(self.archive.read_bytes(), before)

    def test_selected_reference_files_reject_unknown_format_and_limits(self):
        folder = Path(self.directory.name)
        source = folder / 'selected.json'
        source.write_text(json.dumps(self.reference_manifest()), encoding='utf-8')
        with patch('nexus_exchange.scenario_reference_files.OpportunityArchive.open_read_only') as opened:
            for selection in ([], [source]*33, str(source), [folder/'missing.json']):
                with self.subTest(selection_type=type(selection)), self.assertRaises(ValueError):
                    inspect_scenario_files(selection, self.archive, halted=False)
            for raw in (b'{"format":"unknown"}',
                        b'{"format":"nexus-deal-scenario-v1","format":"nexus-deal-report-v1"}',
                        b'{"format":[]}', b' '*(8*MAX_BYTES+1)):
                source.write_bytes(raw)
                with self.assertRaises(ValueError):
                    inspect_scenario_files([source], self.archive, halted=False)
            source.write_bytes(b'{"format":"nexus-prepared-deal-v1"}'.ljust(8*MAX_BYTES))
            with self.assertRaises(ValueError):
                inspect_scenario_files([source]*3, self.archive, halted=False)
            opened.assert_not_called()

    def test_selected_reference_files_halt_checks_before_read_and_lookup(self):
        self.path.write_text(json.dumps(self.reference_manifest()), encoding='utf-8')
        with patch('nexus_exchange.scenario_reference_files.read_selected_json') as reader:
            with self.assertRaises(PermissionError):
                inspect_scenario_files([self.path], self.archive)
            reader.assert_not_called()
            with self.assertRaises(PermissionError):
                inspect_scenario_files([self.path], self.archive, halted=False, halt_check=lambda: True)
            reader.assert_not_called()
            halted = False
            def read_then_halt(*args, **kwargs):
                nonlocal halted
                halted = True
                return self.path.read_bytes()
            reader.side_effect = read_then_halt
            with patch('nexus_exchange.scenario_reference_files.OpportunityArchive.open_read_only') as opened:
                with self.assertRaises(PermissionError):
                    inspect_scenario_files([self.path], self.archive, halted=False,
                                           halt_check=lambda: halted)
                opened.assert_not_called()

    def test_selected_reference_files_missing_archive_is_not_created(self):
        self.path.write_text(json.dumps(self.reference_manifest()), encoding='utf-8')
        missing = Path(self.directory.name) / 'absent.sqlite3'
        with self.assertRaises(ValueError):
            inspect_scenario_files([self.path], missing, halted=False)
        self.assertFalse(missing.exists())
