"""Scoped historical reassessment and bounded duplicate admission."""
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from nexus_exchange.opportunity_archive import OpportunityArchive, MAX_PAYLOAD_BYTES
from nexus_exchange.pipeline import evaluate_snapshots

NOW = datetime(2026, 1, 5, tzinfo=timezone.utc)


def observation(day, *, publisher="test", release_id="r1"):
    release = dict(ocid="ocds-test-1", id=release_id, date="2026-01-01T00:00:00Z",
        tender=dict(status="active", title="Synthetic tender",
        tenderPeriod=dict(endDate="2026-02-01T00:00:00Z"),
        value=dict(amount=123,currency="USD")))
    return evaluate_snapshots(publisher,[release],"https://example.org/data",
        NOW.replace(day=day).isoformat(),now=NOW,halted=False)[0].observation


class ScopedHistoryTests(unittest.TestCase):
    def test_scope_before_limit_and_reassessment_after_restart(self):
        old, newer = observation(2), observation(4)
        unrelated = observation(5, publisher="another")
        other_release = observation(5, release_id="r2")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "history.sqlite3"
            with OpportunityArchive(path) as archive:
                self.assertEqual(archive.record([newer, unrelated, old, other_release]), 4)
            with OpportunityArchive(path) as archive:
                key = old.opportunity.key
                self.assertNotEqual(archive.recent(now=NOW, limit=1)[0].observation.opportunity.key, key)
                history = archive.history_for(key, now=NOW)
                self.assertEqual(tuple(row.observation for row in history), (newer, old))
                self.assertTrue(history[0].screening.eligible_for_review)
                self.assertIn("STALE_OBSERVATION", history[1].screening.reasons)
                self.assertEqual(archive.history_for(key, now=NOW, limit=1), history[:1])
                self.assertIn("DEADLINE_PASSED", archive.history_for(key,
                    now=NOW.replace(month=2))[0].screening.reasons)

    def test_missing_and_invalid_scope_never_fall_back_to_global(self):
        item = observation(4)
        with OpportunityArchive(":memory:") as archive:
            archive.record([item])
            self.assertEqual(archive.history_for("0" * 64, now=NOW), ())
            for bad in (None, True, b"a" * 64, "A" * 64, "a" * 63,
                        "a" * 65, "a" * 64 + "\n", "' OR 1=1 --"):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    archive.history_for(bad, now=NOW)
            for limit in (True, 0, 101):
                with self.subTest(limit=limit), self.assertRaises(ValueError):
                    archive.history_for(item.opportunity.key, now=NOW, limit=limit)
            with self.assertRaises(ValueError):
                archive.history_for(item.opportunity.key, now=NOW.replace(tzinfo=None))
            self.assertEqual(len(archive.recent(now=NOW)), 1)

    def test_scope_retains_corruption_and_durable_namespace_checks(self):
        item, other = observation(4), observation(5, release_id="r2")
        with OpportunityArchive(":memory:") as archive:
            archive.record([item, other])
            archive.db.execute("CREATE TEMP TABLE observations_v1 AS SELECT * FROM main.observations_v1 WHERE 0")
            archive.db.execute("UPDATE main.observations_v1 SET payload='{}' WHERE opportunity_key=?",
                               (other.opportunity.key,))
            self.assertEqual(archive.history_for(item.opportunity.key, now=NOW)[0].observation, item)
            with self.assertRaisesRegex(ValueError, "invalid stored observation"):
                archive.history_for(other.opportunity.key, now=NOW)
            with self.assertRaisesRegex(ValueError, "invalid stored observation"):
                archive.recent(now=NOW)

    def test_duplicate_comparison_does_not_transfer_corrupt_payload(self):
        item, other = observation(4), observation(5, release_id="r2")
        with OpportunityArchive(":memory:") as archive:
            archive.record([item])
            self.assertEqual(archive.record([item]), 0)
            def guarded_text(raw):
                if len(raw) > MAX_PAYLOAD_BYTES:
                    raise AssertionError("oversized payload transferred")
                return raw.decode("utf-8")
            archive.db.text_factory = guarded_text
            archive.db.execute("UPDATE main.observations_v1 SET payload=?",
                               ("x" * (MAX_PAYLOAD_BYTES + 1),))
            with self.assertRaisesRegex(ValueError, "conflicting observation"):
                archive.record([other, item])
            self.assertEqual(archive.db.execute("SELECT count(*) FROM main.observations_v1").fetchone()[0], 1)
            self.assertFalse(archive.db.in_transaction)

    def test_nontext_and_invalid_utf8_duplicate_conflicts(self):
        item = observation(4)
        with OpportunityArchive(":memory:") as archive:
            archive.record([item])
            archive.db.execute("UPDATE main.observations_v1 SET payload=CAST(payload AS BLOB)")
            with self.assertRaisesRegex(ValueError, "conflicting observation"):
                archive.record([item])
            archive.db.execute("UPDATE main.observations_v1 SET payload=CAST(x'ff' AS TEXT)")
            with self.assertRaisesRegex(ValueError, "conflicting observation"):
                archive.record([item])
            self.assertFalse(archive.db.in_transaction)
