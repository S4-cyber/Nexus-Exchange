"""Native archive report evidence pins; real SQLite and scenario evaluator."""
import json
import tempfile
import unittest
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

from desktop import archive_report
from nexus_exchange.opportunity_archive import OpportunityArchive
from nexus_exchange.scenario_import import PINNED_FORMAT, evaluate_scenario
from test_scenario_archive_scope import NOW, observation, party
from test_economics import terms


class ArchivePinPreviewTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "archive.sqlite3"
        self.old = observation()
        later = NOW + timedelta(minutes=1)
        newest = observation(later)
        self.new = replace(newest, opportunity=replace(newest.opportunity,
                                                       title="Updated tender"))
        self.other = observation(later, "other")
        self.now = later
        with OpportunityArchive(self.path) as archive:
            archive.record([self.old, self.new, self.other])
            self.pin = archive.match_latest_observation(self.new, now=self.now)
            self.other_pin = archive.match_latest_observation(self.other, now=self.now)

    def test_read_only_latest_per_release_and_filter(self):
        before = self.path.read_bytes()
        report = archive_report(self.path, now=self.now)
        pins = {(row["key"], row["retrieved_at"]): row["archive_observation_sha256"]
                for row in report["rows"]}
        self.assertEqual(pins, {
            (self.old.opportunity.key, NOW.isoformat()): None,
            (self.new.opportunity.key, self.now.isoformat()): self.pin,
            (self.other.opportunity.key, self.now.isoformat()): self.other_pin})
        old = archive_report(self.path, now=self.now, query="synthetic tender")
        old_rows = [r for r in old["rows"] if r["retrieved_at"] == NOW.isoformat()]
        self.assertEqual(len(old_rows), 1)
        self.assertFalse(any(r["key"] == self.new.opportunity.key and
                             r["retrieved_at"] == self.now.isoformat() for r in old["rows"]))
        self.assertIsNone(old_rows[0]["archive_observation_sha256"])
        self.assertEqual([t["task"] for t in old_rows[0]["research_queue"]], ["CHECK_LATEST"])
        self.assertNotIn("SUPERSEDED_ARCHIVE_OBSERVATION", old_rows[0]["reasons"])
        self.assertTrue(all(r["research_queue"][0]["task"] != "CHECK_LATEST"
                            for r in report["rows"] if r["archive_observation_sha256"]))
        self.assertEqual(self.path.read_bytes(), before)

    def test_exported_pin_is_accepted_by_v2_and_rechecked(self):
        row = archive_report(self.path, now=self.now, query="Updated")["rows"][0]
        data = dict(format=PINNED_FORMAT, opportunity_key=row["key"],
                    retrieved_at=row["retrieved_at"],
                    archive_observation_sha256=row["archive_observation_sha256"],
                    buyer=party("buyer", "b1"), supplier=party("supplier", "s1"),
                    classifications=[dict(scheme="CPV", code="30200000")],
                    region="US-CA", terms=terms())
        manifest = self.path.with_name("scenario.json")
        manifest.write_text(json.dumps(data), encoding="utf-8")
        report = evaluate_scenario(manifest, self.path, now=self.now, halted=False)
        self.assertEqual(report["archive_observation_sha256"], self.pin)
        self.assertFalse(report["assessment"]["external_authority"])
        later = self.now + timedelta(minutes=1)
        with OpportunityArchive(self.path) as archive:
            archive.record([observation(later)])
        with self.assertRaisesRegex(ValueError, "selected observation is absent or superseded"):
            evaluate_scenario(manifest, self.path, now=later, halted=False)

    def test_missing_archive_is_not_created(self):
        missing = self.path.with_name("missing.sqlite3")
        with self.assertRaises(ValueError):
            archive_report(missing, now=self.now)
        self.assertFalse(missing.exists())
