"""Exact release-scoped deal simulation against the real local archive."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from nexus_exchange.opportunity_archive import OpportunityArchive
from nexus_exchange.pipeline import evaluate_snapshots
from nexus_exchange.scenario_import import FORMAT, evaluate_scenario

NOW = datetime(2026, 11, 24, 12, tzinfo=timezone.utc)


def observation(stamp=NOW, release_id="target"):
    release = dict(ocid="ocds-example-1", id=release_id,
        date=(NOW-timedelta(days=1)).isoformat(), tender=dict(status="active",
        title="Synthetic tender", value=dict(amount=1000, currency="USD"),
        tenderPeriod=dict(endDate=(NOW+timedelta(days=7)).isoformat())))
    return evaluate_snapshots("test", [release], "https://example.org/source",
        stamp.isoformat(), now=stamp, halted=False)[0].observation


def party(role, identifier):
    return dict(scheme="EXAMPLE", identifier=identifier, name="Synthetic " + role,
        roles=[role], classifications=[dict(scheme="CPV", code="30200000")],
        regions=["US-CA"], currency="USD", capacity="2000",
        source_url="https://example.org/registry", observed_at=NOW.isoformat())


class ScenarioArchiveScopeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.archive = Path(directory.name) / "archive.sqlite3"
        self.path = Path(directory.name) / "scenario.json"
        self.item = observation()
        self.data = dict(format=FORMAT, opportunity_key=self.item.opportunity.key,
            retrieved_at=NOW.isoformat(), buyer=party("buyer", "b1"),
            supplier=party("supplier", "s1"), classifications=[dict(scheme="CPV", code="30200000")],
            region="US-CA", terms=dict(currency="USD", fee_if_collected="200",
            upfront_cost="20", completion_cost="40", probability_completion="0.5",
            probability_collection_given_completion="0.8", exposure_limit="100",
            assumptions="Synthetic terms only"))
        with OpportunityArchive(self.archive) as archive:
            archive.record([self.item])

    def evaluate(self, now=NOW, **changes):
        self.path.write_text(json.dumps(dict(self.data, **changes)), encoding="utf-8")
        return evaluate_scenario(self.path, self.archive, now=now, halted=False)

    def test_unrelated_discoveries_cannot_displace_selected_release(self):
        later = NOW + timedelta(minutes=2)
        with OpportunityArchive(self.archive) as archive:
            archive.record([observation(later, f"other-{i}") for i in range(100)])
            self.assertNotIn(self.item, [r.observation for r in archive.recent(now=later, limit=100)])
        report = self.evaluate(now=later)
        self.assertEqual(report["observation"]["opportunity"]["key"], self.item.opportunity.key)
        self.assertTrue(report["assessment"]["eligible_for_review"])
        self.assertFalse(report["assessment"]["external_authority"])

    def test_unrelated_corruption_does_not_block_scoped_simulation(self):
        other = observation(NOW + timedelta(minutes=1), "other")
        with OpportunityArchive(self.archive) as archive:
            archive.record([other])
            archive.db.execute("UPDATE main.observations_v1 SET payload='{}' WHERE opportunity_key=?",
                (other.opportunity.key,))
        self.assertTrue(self.evaluate(now=other.opportunity.retrieved_at)["assessment"]["eligible_for_review"])

    def test_newest_selected_snapshot_is_required_even_amid_unrelated_rows(self):
        later = NOW + timedelta(minutes=1)
        newest = observation(later)
        with OpportunityArchive(self.archive) as archive:
            archive.record([newest])
            archive.record([observation(later + timedelta(minutes=1), f"other-{i}") for i in range(100)])
        with self.assertRaisesRegex(ValueError, "selected observation is absent or superseded"):
            self.evaluate(now=later + timedelta(minutes=1))
        report = self.evaluate(now=later + timedelta(minutes=1), retrieved_at=later.isoformat())
        self.assertEqual(report["observation"]["opportunity"]["retrieved_at"], later.isoformat())
        self.assertFalse(report["assessment"]["external_authority"])

    def test_corrupt_newest_selected_snapshot_never_falls_back(self):
        later = NOW + timedelta(minutes=1)
        with OpportunityArchive(self.archive) as archive:
            archive.record([observation(later)])
            archive.db.execute("UPDATE main.observations_v1 SET payload='{}' WHERE opportunity_key=? AND retrieved_at=?",
                (self.item.opportunity.key, later.isoformat(timespec="microseconds")))
        with self.assertRaisesRegex(ValueError, "invalid stored observation"):
            self.evaluate(now=later)

    def test_unknown_key_and_stale_selected_snapshot(self):
        with self.assertRaisesRegex(ValueError, "opportunity absent"):
            self.evaluate(opportunity_key="0" * 64)
        report = self.evaluate(now=NOW + timedelta(days=2))
        self.assertIn("OPPORTUNITY_STALE_OBSERVATION", report["assessment"]["reasons"])
        self.assertFalse(report["assessment"]["eligible_for_review"])
