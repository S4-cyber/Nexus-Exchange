"""Owned compiled manifests: atomically retain selected active release lineage."""
import json
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from nexus_exchange.local_import import evaluate_file, FORMAT
from nexus_exchange.opportunity_archive import OpportunityArchive

NOW = datetime(2026, 1, 5, tzinfo=timezone.utc)


def release(ocid, release_id, day=1):
    return dict(ocid=ocid, id=release_id, date=f"2026-01-0{day}T00:00:00Z",
        tag=["compiled"], tender=dict(status="active", title="Synthetic tender",
        value=dict(amount=100,currency="USD"),
        tenderPeriod=dict(endDate="2026-02-01T00:00:00Z")))


class ImportLineageTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "manifest.json"
        self.db = Path(directory.name) / "archive.sqlite3"

    def evaluate(self, releases, publisher="test", halted=False):
        self.path.write_text(json.dumps(dict(format=FORMAT,publisher=publisher,
            source_url="https://example.org/data",retrieved_at=NOW.isoformat(),
            releases=releases)),encoding="utf-8")
        return evaluate_file(self.path,now=NOW,halted=halted)

    def test_selected_release_lineage_survives_restart_and_multiple_imports(self):
        first = self.evaluate([release("p1","r1"),release("p2","r1")])
        second = self.evaluate([release("p1","r1"),release("p1","r2",2)])
        other = self.evaluate([release("p1","r2",2)],publisher="other")
        with OpportunityArchive(self.db) as archive:
            self.assertEqual(archive.record_reviews(first),2)
            self.assertEqual(archive.record_reviews(second),1)
            self.assertEqual(archive.record_reviews(second),0)
            archive.record_reviews(other)
        with OpportunityArchive(self.db) as archive:
            rows = archive.known_process_history("test","p1",now=NOW)
            self.assertEqual({r.observation for r in rows},
                {first[0].observation,second[0].observation})
            self.assertEqual(len(archive.known_process_history("test","p2",now=NOW)),1)
            self.assertEqual(len(archive.known_process_history("other","p1",now=NOW)),1)

    def test_conflicting_lineage_rolls_back_entire_multi_process_batch(self):
        reviews = self.evaluate([release("p1","r1"),release("p2","r2")])
        with OpportunityArchive(self.db) as archive:
            archive.record_reviews(reviews[1:])
            archive.db.execute("UPDATE main.process_lineage_v1 SET release_id='wrong'")
            with self.assertRaisesRegex(ValueError,"conflicting process lineage"):
                archive.record_reviews(reviews)
            self.assertEqual(archive.known_process_history("test","p1",now=NOW),())
            self.assertEqual(len(archive.recent(now=NOW)),1)

    def test_forged_lineage_rejected_before_any_write(self):
        reviews = self.evaluate([release("p1","r1"),release("p2","r2")])
        with OpportunityArchive(self.db) as archive:
            for lineage in (("wrong","r2"),("p2","wrong"),["p2","r2"],("p2",),True):
                with self.subTest(lineage=lineage), self.assertRaises(ValueError):
                    archive.record_reviews((reviews[0],replace(reviews[1],lineage=lineage)))
            self.assertEqual(archive.recent(now=NOW),())
            self.assertEqual(archive.known_process_history("test","p1",now=NOW),())

    def test_legacy_review_without_lineage_is_not_guessed(self):
        review = self.evaluate([release("p1","r1")])[0]
        with OpportunityArchive(self.db) as archive:
            archive.record_reviews([replace(review,lineage=None)])
            self.assertEqual(archive.known_process_history("test","p1",now=NOW),())
            self.assertEqual(archive.record_reviews([review]),0)
            self.assertEqual(len(archive.known_process_history("test","p1",now=NOW)),1)

    def test_halt_and_invalid_batch_still_fail_closed(self):
        with self.assertRaises(PermissionError):
            self.evaluate([release("p1","r1")],halted=True)
        invalid = release("p2","r2")
        invalid["tender"]["status"] = "cancelled"
        with self.assertRaises(ValueError):
            self.evaluate([release("p1","r1"),invalid])
        with OpportunityArchive(self.db) as archive:
            self.assertEqual(archive.recent(now=NOW),())

    def test_overflow_rolls_back_other_processes_in_same_import(self):
        initial = self.evaluate([release("p1","r1")])
        # Each manifest selects one release per process. Separate manifests
        # supply two new identities for p1 within a single archive transaction.
        other = self.evaluate([release("p0","r1")])
        first = self.evaluate([release("p1","r2",2)])
        second = self.evaluate([release("p1","r3",3)])
        from unittest.mock import patch
        with OpportunityArchive(self.db) as archive:
            archive.record_reviews(initial)
            with patch("nexus_exchange.opportunity_archive.MAX_BATCH", 3):
                # Fill the process to three known releases.
                archive.record_reviews(first + second)
                overflow = self.evaluate([release("p1","r4",4)])
                with self.assertRaisesRegex(ValueError, "process lineage capacity"):
                    archive.record_reviews(other + overflow)
                self.assertEqual(archive.known_process_history("test","p0",now=NOW),())
                self.assertEqual(len(archive.known_process_history("test","p1",now=NOW)),3)
                self.assertEqual(archive.history_for(overflow[0].observation.opportunity.key,now=NOW),())
