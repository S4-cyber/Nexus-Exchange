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
from nexus_exchange.opportunity_archive import OpportunityArchive
from nexus_exchange.scenario_import import (evaluate_scenario, FORMAT, MAX_BYTES,
    PINNED_FORMAT, inspect_scenario_references, prepare_full_scenario)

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
