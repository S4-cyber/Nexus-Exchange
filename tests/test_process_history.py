"""Explicit, bounded cross-release historical lookup; no active tender index."""
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from nexus_exchange.opportunity_archive import OpportunityArchive
from nexus_exchange.pipeline import evaluate_snapshots

NOW = datetime(2026, 1, 5, tzinfo=timezone.utc)


def observation(day, *, publisher="test", ocid="ocds-test-1", release_id="r1"):
    release = dict(ocid=ocid, id=release_id, date="2026-01-01T00:00:00Z",
        tender=dict(status="active", title="Synthetic tender",
        tenderPeriod=dict(endDate="2026-02-01T00:00:00Z"),
        value=dict(amount=123,currency="USD")))
    return evaluate_snapshots(publisher,[release],"https://example.org/data",
        NOW.replace(day=day).isoformat(),now=NOW,halted=False)[0].observation


class ProcessHistoryTests(unittest.TestCase):
    def test_cross_release_scope_before_limit_and_restart(self):
        old, newer = observation(2), observation(4, release_id="r2")
        unrelated = (observation(5, publisher="another"),
                     observation(5, ocid="ocds-test-2"),
                     observation(5, release_id="unlisted"))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "history.sqlite3"
            with OpportunityArchive(path) as archive:
                archive.record([old, newer, *unrelated])
            with OpportunityArchive(path) as archive:
                history = archive.history_for_process("test", "ocds-test-1", ["r1", "r2"], now=NOW)
                self.assertEqual(tuple(row.observation for row in history), (newer, old))
                self.assertIn("STALE_OBSERVATION", history[1].screening.reasons)
                self.assertEqual(archive.history_for_process("test", "ocds-test-1", ["r2", "r1"],
                    now=NOW, limit=1), history[:1])
                self.assertEqual(archive.history_for_process("test", "ocds-test-1", ["r1"], now=NOW),
                    archive.history_for(old.opportunity.key, now=NOW))
                self.assertIn("DEADLINE_PASSED", archive.history_for_process("test", "ocds-test-1",
                    ["r2"], now=NOW.replace(month=2))[0].screening.reasons)

    def test_missing_and_invalid_scope_never_become_global(self):
        with OpportunityArchive(":memory:") as archive:
            archive.record([observation(4)])
            self.assertEqual(archive.history_for_process("test", "ocds-test-1", ["unknown"], now=NOW), ())
            for publisher, ocid, ids in (("test", "ocds-test-1", []), ("test", "ocds-test-1", "r1"),
                    ("test", "ocds-test-1", ["r1"] * 2), ("test", "ocds-test-1", list(map(str, range(101)))),
                    ("test", "ocds-test-1", [None]), ("test", "ocds-test-1", ["r#1"]),
                    ("test", "ocds-test-1", ["r1 "]), ("test", "ocds-test-1", ["\ud800"]),
                    (" test", "ocds-test-1", ["r1"]), ("x"*101, "ocds-test-1", ["r1"]),
                    ("test", "ocds-test-1\n", ["r1"]), ("test", None, ["r1"])):
                with self.subTest(publisher=publisher, ocid=ocid, ids=ids), self.assertRaises(ValueError):
                    archive.history_for_process(publisher, ocid, ids, now=NOW)
            for limit in (True, 0, 101):
                with self.subTest(limit=limit), self.assertRaises(ValueError):
                    archive.history_for_process("test", "ocds-test-1", ["r1"], now=NOW, limit=limit)
            with self.assertRaises(ValueError):
                archive.history_for_process("test", "ocds-test-1", ["r1"], now=NOW.replace(tzinfo=None))
            self.assertEqual(len(archive.recent(now=NOW)), 1)

    def test_equal_time_order_and_maximum_scope(self):
        items = [observation(4, release_id=f"r{i}") for i in range(100)]
        with OpportunityArchive(":memory:") as archive:
            archive.record(list(reversed(items)))
            ids = [f"r{i}" for i in range(100)]
            result = archive.history_for_process("test", "ocds-test-1", ids, now=NOW, limit=100)
            self.assertEqual(tuple(row.observation for row in result),
                tuple(sorted(items, key=lambda item: item.opportunity.key)))
            self.assertEqual(archive.history_for_process("test", "ocds-test-1", tuple(reversed(ids)),
                now=NOW, limit=3), result[:3])

    def test_selected_corruption_fails_closed_and_unrelated_rows_stay_out(self):
        first, second = observation(4), observation(5, release_id="r2")
        with OpportunityArchive(":memory:") as archive:
            archive.record([first, second])
            archive.db.execute("CREATE TEMP TABLE observations_v1 AS SELECT * FROM main.observations_v1 WHERE 0")
            archive.db.execute("UPDATE main.observations_v1 SET payload='{}' WHERE opportunity_key=?",
                (second.opportunity.key,))
            result = archive.history_for_process("test", "ocds-test-1", ["r1"], now=NOW)
            self.assertEqual(result[0].observation, first)
            with self.assertRaisesRegex(ValueError, "invalid stored observation"):
                archive.history_for_process("test", "ocds-test-1", ["r1", "r2"], now=NOW)
