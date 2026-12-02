"""Known active-release lineage, not current process status or complete coverage."""
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from nexus_exchange.ocds_adapter import map_active_tender
from nexus_exchange.opportunity_archive import OpportunityArchive

NOW = datetime(2026, 1, 5, tzinfo=timezone.utc)


def observation(release_id="r1", *, publisher="test", ocid="process", day=4):
    release = dict(ocid=ocid, id=release_id, date="2026-01-01T00:00:00Z",
        tender=dict(status="active", title="Synthetic tender",
        tenderPeriod=dict(endDate="2026-02-01T00:00:00Z"),
        value=dict(amount=123, currency="USD")))
    return map_active_tender(publisher, release, "https://example.org/data",
        NOW.replace(day=day).isoformat())


class PersistentProcessLineageTests(unittest.TestCase):
    def test_restart_and_exact_scope(self):
        a, b = observation(day=2), observation("r2")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "archive.sqlite3"
            with OpportunityArchive(path) as archive:
                archive.record_for_process("test", "process", {"r1": a})
                archive.record_for_process("test", "process", {"r2": b})
                archive.record_for_process("other", "process", {"r2": observation("r2", publisher="other", day=5)})
                archive.record_for_process("test", "other", {"r2": observation("r2", ocid="other", day=5)})
            with OpportunityArchive(path) as archive:
                rows = archive.known_process_history("test", "process", now=NOW)
                self.assertEqual(tuple(r.observation for r in rows), (b, a))
                self.assertIn("STALE_OBSERVATION", rows[1].screening.reasons)
                self.assertEqual(archive.known_process_history("test", "process", now=NOW, limit=1), rows[:1])
                self.assertEqual(archive.known_process_history("test", "absent", now=NOW), ())

    def test_legacy_rows_not_guessed_and_registration_idempotent(self):
        a = observation()
        with OpportunityArchive(":memory:") as archive:
            archive.record([a])
            self.assertEqual(archive.known_process_history("test", "process", now=NOW), ())
            self.assertEqual(archive.record_for_process("test", "process", {"r1": a}), 0)
            self.assertEqual(archive.record_for_process("test", "process", {"r1": a}), 0)
            self.assertEqual(archive.known_process_history("test", "process", now=NOW)[0].observation, a)

    def test_mismatched_identity_and_invalid_scope_write_nothing(self):
        a = observation()
        with OpportunityArchive(":memory:") as archive:
            for publisher, ocid, items in (("wrong", "process", {"r1": a}),
                    ("test", "wrong", {"r1": a}), ("test", "process", {"r2": a}),
                    ("test", "process", {"r1": a, "bad": a}),
                    ("test", "process", {"r1 ": a}), ("test", "process", {})):
                with self.subTest(publisher=publisher, ocid=ocid, items=items), self.assertRaises(ValueError):
                    archive.record_for_process(publisher, ocid, items)
            self.assertEqual(archive.recent(now=NOW), ())
            self.assertEqual(archive.known_process_history("test", "process", now=NOW), ())
            for publisher, ocid in ((" test", "process"), ("test", ""), ("test", "\ud800")):
                with self.assertRaises(ValueError):
                    archive.known_process_history(publisher, ocid, now=NOW)

    def test_conflict_rolls_back_lineage_and_observations(self):
        a, b = observation(), observation("r2")
        conflict = replace(b, opportunity=replace(b.opportunity, title="Conflict"))
        with OpportunityArchive(":memory:") as archive:
            archive.record([b])
            with self.assertRaisesRegex(ValueError, "conflicting observation"):
                archive.record_for_process("test", "process", {"r1": a, "r2": conflict})
            self.assertEqual(archive.known_process_history("test", "process", now=NOW), ())
            self.assertEqual(tuple(r.observation for r in archive.recent(now=NOW)), (b,))

    def test_corrupt_mapping_and_temporary_shadow(self):
        a = observation()
        with OpportunityArchive(":memory:") as archive:
            archive.db.execute("CREATE TEMP TABLE process_lineage_v1 AS SELECT * FROM main.process_lineage_v1 WHERE 0")
            archive.record_for_process("test", "process", {"r1": a})
            self.assertEqual(archive.known_process_history("test", "process", now=NOW)[0].observation, a)
            self.assertEqual(archive.db.execute("SELECT COUNT(*) FROM temp.process_lineage_v1").fetchone()[0], 0)
            archive.db.execute("UPDATE main.process_lineage_v1 SET release_id='wrong'")
            with self.assertRaisesRegex(ValueError, "invalid stored lineage"):
                archive.known_process_history("test", "process", now=NOW)
            with self.assertRaisesRegex(ValueError, "conflicting process lineage"):
                archive.record_for_process("test", "process", {"r1": a})

    def test_scope_bound_never_silently_truncates(self):
        with OpportunityArchive(":memory:") as archive:
            archive.record_for_process("test", "process", {"r1": observation(), "r2": observation("r2")})
            with patch("nexus_exchange.opportunity_archive.MAX_BATCH", 1):
                with self.assertRaisesRegex(ValueError, "process lineage capacity"):
                    archive.known_process_history("test", "process", now=NOW)
            with self.assertRaises(ValueError):
                archive.known_process_history("test", "absent", now=NOW, limit=True)

    def test_write_capacity_preserves_history_and_existing_identity(self):
        with OpportunityArchive(":memory:") as archive:
            batch = {f"r{i}": observation(f"r{i}") for i in range(100)}
            self.assertEqual(archive.record_for_process("test", "process", batch), 100)
            self.assertEqual(archive.record_for_process("test", "process", {"r99": batch["r99"]}), 0)
            self.assertEqual(archive.record_for_process("test", "process", {"r99": observation("r99", day=5)}), 1)
            extra = observation("extra")
            with self.assertRaisesRegex(ValueError, "process lineage capacity"):
                archive.record_for_process("test", "process", {"extra": extra})
            self.assertEqual(archive.history_for(extra.opportunity.key, now=NOW), ())
            self.assertEqual(len(archive.known_process_history("test", "process", now=NOW, limit=100)), 100)
            self.assertFalse(archive.db.in_transaction)
            self.assertEqual(archive.record_for_process("other", "process",
                {"extra": observation("extra", publisher="other")}), 1)
            self.assertEqual(archive.record_for_process("test", "other",
                {"extra": observation("extra", ocid="other")}), 1)

    def test_legacy_registration_at_capacity_preserves_unregistered_observation(self):
        with OpportunityArchive(":memory:") as archive:
            archive.record_for_process("test", "process", {"r1": observation()})
            extra = observation("r2")
            archive.record([extra])
            archive.db.execute("CREATE TEMP TABLE process_lineage_v1 AS SELECT * FROM main.process_lineage_v1 WHERE 0")
            with patch("nexus_exchange.opportunity_archive.MAX_BATCH", 1):
                with self.assertRaisesRegex(ValueError, "process lineage capacity"):
                    archive.record_for_process("test", "process", {"r2": extra})
                self.assertEqual(len(archive.known_process_history("test", "process", now=NOW)), 1)
            self.assertEqual(archive.history_for(extra.opportunity.key, now=NOW)[0].observation, extra)
            self.assertEqual(archive.db.execute("SELECT COUNT(*) FROM temp.process_lineage_v1").fetchone()[0], 0)
