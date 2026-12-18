import tempfile
import sqlite3
import unittest
from dataclasses import replace
from datetime import datetime, timezone, timedelta
from pathlib import Path
from decimal import Decimal
from unittest.mock import patch

from nexus_exchange.opportunity_archive import (OpportunityArchive, MAX_PAYLOAD_BYTES,
                                               validate_observation_snapshot, inspect_archive_pins)
from nexus_exchange.pipeline import evaluate_snapshots

NOW = datetime(2026, 1, 2, tzinfo=timezone.utc)

def observation():
    release = dict(ocid="ocds-test-1", id="r1", date="2026-01-01T00:00:00Z",
        tender=dict(status="active", title="Synthetic tender",
        tenderPeriod=dict(endDate="2026-02-01T00:00:00Z"),
        value=dict(amount=123,currency="USD")))
    return evaluate_snapshots("test",[release],"https://example.org/data",
        NOW.isoformat(),now=NOW,halted=False)[0].observation

class ArchiveTests(unittest.TestCase):
    def test_restart_idempotency_and_freshness(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "archive.sqlite3"
            item = observation()
            with OpportunityArchive(path) as archive:
                self.assertEqual(archive.record([item]), 1)
                self.assertEqual(archive.record([item]), 0)
            with OpportunityArchive(path) as archive:
                recent = archive.recent(now=NOW)
                self.assertEqual(recent[0].observation, item)
                self.assertTrue(recent[0].screening.eligible_for_review)
                later = archive.recent(now=NOW.replace(day=5))
                self.assertIn("STALE_OBSERVATION",later[0].screening.reasons)

    def test_conflict_rolls_back_entire_batch(self):
        item = observation()
        conflict = replace(item, opportunity=replace(item.opportunity,title="Different title"))
        with OpportunityArchive(":memory:") as archive:
            with self.assertRaises(ValueError):
                archive.record([item,conflict])
            self.assertEqual(archive.recent(now=NOW), ())

    def test_invalid_observation_and_bounds(self):
        item = observation()
        with OpportunityArchive(":memory:") as archive:
            for bad in (replace(item,release_key="bad"),
                        replace(item,published_at=NOW.replace(day=3)),
                        replace(item,opportunity=replace(item.opportunity,key="bad"))):
                with self.assertRaises(ValueError):
                    archive.record([bad])
            with self.assertRaises(ValueError):
                archive.recent(now=NOW,limit=101)
            self.assertEqual(archive.recent(now=NOW), ())

    def test_invalid_model_amount_rejected_before_rendering_and_batch_write(self):
        item = observation()
        with OpportunityArchive(":memory:") as archive:
            for amount in (Decimal("1E+1000"), Decimal("1E-1000"),
                           Decimal("1.00000"), Decimal("-0"), Decimal("sNaN"),
                           123, 123.0, True):
                bad = replace(item, opportunity=replace(item.opportunity, amount=amount))
                with self.subTest(amount=amount), patch(
                        "nexus_exchange.decimal_amount.format", create=True,
                        wraps=format) as render, patch(
                        "nexus_exchange.opportunity_archive.format", create=True,
                        wraps=format) as old_render:
                    with self.assertRaises(ValueError):
                        archive.record([bad])
                    render.assert_not_called()
                    old_render.assert_not_called()
                with self.assertRaises(ValueError):
                    archive.record([item, bad])
                self.assertEqual(archive.recent(now=NOW), ())
            self.assertEqual(archive.record([item]), 1)
            self.assertEqual(archive.record([item]), 0)

    def test_temporary_shadow_cannot_hide_persistent_history(self):
        item = observation()
        with OpportunityArchive(":memory:") as archive:
            archive.record([item])
            archive.db.execute("CREATE TEMP TABLE observations_v1 AS SELECT * FROM main.observations_v1 WHERE 0")
            self.assertEqual(archive.recent(now=NOW)[0].observation, item)
            archive.db.execute("INSERT INTO temp.observations_v1 VALUES ('bad','9999','{}')")
            self.assertEqual(archive.recent(now=NOW)[0].observation, item)

    def test_temporary_shadow_cannot_divert_new_observation(self):
        item = observation()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "archive.sqlite3"
            with OpportunityArchive(path) as archive:
                archive.db.execute("CREATE TEMP TABLE observations_v1 AS SELECT * FROM main.observations_v1 WHERE 0")
                self.assertEqual(archive.record([item]), 1)
                self.assertEqual(archive.db.execute("SELECT COUNT(*) FROM temp.observations_v1").fetchone()[0], 0)
                self.assertEqual(archive.record([item]), 0)
            with OpportunityArchive(path) as archive:
                self.assertEqual(archive.recent(now=NOW)[0].observation, item)

    def test_temporary_shadow_cannot_bypass_conflict_or_capacity(self):
        item = observation()
        conflict = replace(item, opportunity=replace(item.opportunity, title="Changed title"))
        newer = replace(item, opportunity=replace(item.opportunity, retrieved_at=NOW.replace(day=3)))
        with OpportunityArchive(":memory:") as archive:
            archive.record([item])
            archive.db.execute("CREATE TEMP TABLE observations_v1 AS SELECT * FROM main.observations_v1 WHERE 0")
            with self.assertRaisesRegex(ValueError, "conflicting observation"):
                archive.record([conflict])
            with patch("nexus_exchange.opportunity_archive.MAX_ROWS", 1):
                self.assertEqual(archive.record([item]), 0)
                with self.assertRaisesRegex(ValueError, "archive capacity"):
                    archive.record([newer])
            self.assertEqual(archive.recent(now=NOW)[0].observation, item)
            self.assertEqual(archive.db.execute("SELECT COUNT(*) FROM temp.observations_v1").fetchone()[0], 0)


    def test_corrupt_payload_rejected_before_json_decode(self):
        item = observation()
        with OpportunityArchive(":memory:") as archive:
            archive.record([item])
            for payload in (" " * (MAX_PAYLOAD_BYTES + 1),
                            "😀" * (MAX_PAYLOAD_BYTES // 4 + 1),
                            sqlite3.Binary(b"{}")):
                with self.subTest(kind=type(payload)):
                    archive.db.execute("UPDATE main.observations_v1 SET payload=?", (payload,))
                    with patch("nexus_exchange.opportunity_archive.json.loads",
                               side_effect=AssertionError("must not decode")) as decode:
                        with self.assertRaisesRegex(ValueError, "invalid stored observation"):
                            archive.recent(now=NOW)
                        decode.assert_not_called()

    def test_corrupt_identity_projection_rejected_before_json_decode(self):
        item = observation()
        with OpportunityArchive(":memory:") as archive:
            archive.record([item])
            original = archive.db.execute(
                "SELECT opportunity_key,retrieved_at FROM main.observations_v1").fetchone()
            for column, position, valid in (("opportunity_key", 0, original[0]),
                                             ("retrieved_at", 1, original[1])):
                for bad in ("9" * (MAX_PAYLOAD_BYTES + 1),
                            "😀" * 65, sqlite3.Binary(valid.encode("ascii"))):
                    with self.subTest(column=column, kind=type(bad)):
                        archive.db.execute(
                            f"UPDATE main.observations_v1 SET {column}=?", (bad,))
                        projected = []
                        def capture(cursor, row):
                            projected.append(row)
                            return row
                        archive.db.row_factory = capture
                        try:
                            with patch("nexus_exchange.opportunity_archive.json.loads",
                                       side_effect=AssertionError("must not decode")) as decode:
                                with self.assertRaisesRegex(ValueError, "invalid stored observation"):
                                    archive.recent(now=NOW)
                                decode.assert_not_called()
                            self.assertEqual(len(projected), 1)
                            self.assertIsNone(projected[0][position])
                            if column == "retrieved_at":
                                with self.assertRaisesRegex(ValueError, "invalid stored observation"):
                                    archive.history_for(original[0], now=NOW)
                                self.assertIsNone(projected[-1][position])
                        finally:
                            archive.db.row_factory = None
                            archive.db.execute(
                                f"UPDATE main.observations_v1 SET {column}=?", (valid,))
            self.assertEqual(archive.recent(now=NOW)[0].observation, item)

    def test_corrupt_payload_shape_and_depth_fail_closed(self):
        item = observation()
        with OpportunityArchive(":memory:") as archive:
            archive.record([item])
            for payload in ("[]", "null", "{}", '{"raw":{}}',
                            "[" * 1500 + "]" * 1500, "{",
                            '{"raw":null,"published_at":"2026-01-01T00:00:00Z"}'):
                with self.subTest(payload=payload[:20]):
                    archive.db.execute("UPDATE main.observations_v1 SET payload=?", (payload,))
                    with self.assertRaisesRegex(ValueError, "invalid stored observation"):
                        archive.recent(now=NOW)

    def test_long_valid_unicode_payload_remains_readable(self):
        item = observation()
        prefix = "https://example.org/"
        item = replace(item, opportunity=replace(item.opportunity,
            title="😀" * 512, source_url=prefix + "😀" * (2048 - len(prefix))))
        with OpportunityArchive(":memory:") as archive:
            self.assertEqual(archive.record([item]), 1)
            self.assertEqual(archive.recent(now=NOW)[0].observation, item)
            self.assertEqual(archive.record([item]), 0)

    def test_archive_mutation_hooks_fail_closed(self):
        item = observation()
        hooks = (
            "CREATE TRIGGER ignore_observation BEFORE INSERT ON observations_v1 "
            "BEGIN SELECT RAISE(IGNORE); END",
            "CREATE TEMP TRIGGER ignore_lineage BEFORE INSERT ON main.process_lineage_v1 "
            "BEGIN SELECT RAISE(IGNORE); END",
            "CREATE TRIGGER mutate AFTER INSERT ON observations_v1 "
            "BEGIN UPDATE observations_v1 SET payload='changed'; END",
        )
        for hook in hooks:
            with self.subTest(hook=hook), OpportunityArchive(":memory:") as archive:
                archive.db.execute(hook)
                with self.assertRaisesRegex(ValueError, "archive mutation hooks"):
                    archive.record_for_process("test", "ocds-test-1", {"r1": item})
                self.assertEqual(archive.recent(now=NOW), ())
                self.assertEqual(archive.db.execute(
                    "SELECT COUNT(*) FROM main.process_lineage_v1").fetchone(), (0,))
                self.assertFalse(archive.db.in_transaction)

    def test_unrelated_trigger_preserves_idempotent_process_record(self):
        item = observation()
        with OpportunityArchive(":memory:") as archive:
            archive.db.execute("CREATE TABLE unrelated (n INTEGER)")
            archive.db.execute("CREATE TRIGGER other BEFORE INSERT ON unrelated "
                               "BEGIN SELECT RAISE(IGNORE); END")
            self.assertEqual(archive.record_for_process(
                "test", "ocds-test-1", {"r1": item}), 1)
            self.assertEqual(archive.record_for_process(
                "test", "ocds-test-1", {"r1": item}), 0)
            self.assertEqual(archive.known_process_history(
                "test", "ocds-test-1", now=NOW)[0].observation, item)


class ObservationSnapshotTests(unittest.TestCase):
    def test_canonical_rows_and_temp_shadow(self):
        with OpportunityArchive(":memory:") as archive:
            archive.record([observation()])
            archive.db.execute("CREATE TEMP TABLE observations_v1 AS SELECT * FROM main.observations_v1 WHERE 0")
            archive.db.execute("PRAGMA query_only=ON")
            archive.db.execute("BEGIN")
            self.assertEqual(validate_observation_snapshot(archive.db), 1)
            self.assertEqual(archive.recent(now=NOW)[0].observation, observation())

    def test_corruption_outside_recent_window_rejected(self):
        item = observation()
        with OpportunityArchive(":memory:") as archive:
            archive.record([replace(item, opportunity=replace(item.opportunity,
                retrieved_at=NOW + timedelta(seconds=i))) for i in range(100)])
            archive.record([replace(item, opportunity=replace(item.opportunity,
                retrieved_at=NOW + timedelta(seconds=100)))])
            archive.db.execute("UPDATE main.observations_v1 SET payload='{}' WHERE retrieved_at=?",
                               (NOW.isoformat(timespec="microseconds"),))
            self.assertEqual(len(archive.recent(now=NOW,limit=100)), 100)
            archive.db.execute("PRAGMA query_only=ON")
            archive.db.execute("BEGIN")
            with self.assertRaisesRegex(ValueError, "invalid stored observation"):
                validate_observation_snapshot(archive.db)

    def test_snapshot_requires_read_policy_and_capacity(self):
        item = observation()
        with OpportunityArchive(":memory:") as archive:
            archive.record([item, replace(item, opportunity=replace(item.opportunity,
                retrieved_at=NOW + timedelta(seconds=1)))])
            with self.assertRaisesRegex(ValueError, "read-only archive"):
                validate_observation_snapshot(archive.db)
            archive.db.execute("PRAGMA query_only=ON")
            archive.db.execute("BEGIN")
            with patch("nexus_exchange.opportunity_archive.MAX_ROWS",1):
                with self.assertRaisesRegex(ValueError, "capacity"):
                    validate_observation_snapshot(archive.db)

    def test_duplicate_canonical_rows_rejected_even_without_primary_key(self):
        with OpportunityArchive(":memory:") as archive:
            archive.record([observation()])
            archive.db.execute("ALTER TABLE main.observations_v1 RENAME TO original_observations")
            archive.db.execute("CREATE TABLE main.observations_v1 AS SELECT * FROM main.original_observations")
            archive.db.execute("INSERT INTO main.observations_v1 SELECT * FROM main.original_observations")
            archive.db.execute("PRAGMA query_only=ON")
            archive.db.execute("BEGIN")
            with self.assertRaisesRegex(ValueError, "duplicate archive"):
                validate_observation_snapshot(archive.db)



class LineageSnapshotTests(unittest.TestCase):
    def test_valid_lineage_and_legacy_absence(self):
        item = observation()
        with OpportunityArchive(":memory:") as archive:
            archive.record_for_process("test", "ocds-test-1", {"r1": item})
            archive.db.execute("CREATE TEMP TABLE process_lineage_v1 (n INTEGER)")
            archive.db.execute("PRAGMA query_only=ON")
            archive.db.execute("BEGIN")
            self.assertEqual(validate_observation_snapshot(archive.db), 1)
            archive.db.execute("ROLLBACK")
            archive.db.execute("PRAGMA query_only=OFF")
            archive.db.execute("DROP TABLE main.process_lineage_v1")
            archive.db.execute("PRAGMA query_only=ON")
            archive.db.execute("BEGIN")
            self.assertEqual(validate_observation_snapshot(archive.db), 1)

    def test_invalid_and_oversized_lineage_identity(self):
        for bad in ("other", "x" * 1025, sqlite3.Binary(b"r1"), "r#1"):
            with self.subTest(kind=type(bad)), OpportunityArchive(":memory:") as archive:
                archive.record_for_process("test", "ocds-test-1", {"r1": observation()})
                archive.db.execute("UPDATE main.process_lineage_v1 SET release_id=?", (bad,))
                archive.db.execute("PRAGMA query_only=ON")
                archive.db.execute("BEGIN")
                with self.assertRaisesRegex(ValueError, "archive lineage"):
                    validate_observation_snapshot(archive.db)

    def test_orphaned_lineage(self):
        with OpportunityArchive(":memory:") as archive:
            archive.record_for_process("test", "ocds-test-1", {"r1": observation()})
            archive.db.execute("DELETE FROM main.observations_v1")
            archive.db.execute("PRAGMA query_only=ON")
            archive.db.execute("BEGIN")
            with self.assertRaisesRegex(ValueError, "archive lineage reference"):
                validate_observation_snapshot(archive.db)

    def test_duplicate_lineage_without_primary_key(self):
        with OpportunityArchive(":memory:") as archive:
            archive.record_for_process("test", "ocds-test-1", {"r1": observation()})
            archive.db.execute("ALTER TABLE main.process_lineage_v1 RENAME TO original_lineage")
            archive.db.execute("CREATE TABLE main.process_lineage_v1 AS SELECT * FROM original_lineage")
            archive.db.execute("INSERT INTO main.process_lineage_v1 SELECT * FROM original_lineage")
            archive.db.execute("PRAGMA query_only=ON")
            archive.db.execute("BEGIN")
            with self.assertRaisesRegex(ValueError, "archive lineage reference"):
                validate_observation_snapshot(archive.db)

    def test_lineage_view_or_trigger_rejected(self):
        for sql in (
            ("DROP TABLE main.process_lineage_v1", "CREATE VIEW main.process_lineage_v1 AS SELECT 1"),
            ("CREATE TRIGGER broken AFTER INSERT ON process_lineage_v1 BEGIN SELECT 1; END",),
        ):
            with self.subTest(sql=sql), OpportunityArchive(":memory:") as archive:
                for statement in sql:
                    archive.db.execute(statement)
                archive.db.execute("PRAGMA query_only=ON")
                archive.db.execute("BEGIN")
                with self.assertRaisesRegex(ValueError, "archive lineage"):
                    validate_observation_snapshot(archive.db)


class HistoricalPinInspectionTests(unittest.TestCase):
    def pin(self, archive, item):
        return dict(opportunity_key=item.opportunity.key,
                    retrieved_at=item.opportunity.retrieved_at.isoformat(),
                    archive_observation_sha256=archive.match_latest_observation(item, now=item.opportunity.retrieved_at))

    def read(self, archive):
        archive.db.execute("PRAGMA query_only=ON")
        archive.db.execute("BEGIN")

    def test_superseded_pin_matches_without_authority_or_temp_shadow(self):
        item = observation()
        with OpportunityArchive(":memory:") as archive:
            archive.record([item])
            old = self.pin(archive, item)
            newer = replace(item, opportunity=replace(item.opportunity,
                retrieved_at=NOW + timedelta(seconds=1)))
            archive.record([newer])
            archive.db.execute("CREATE TEMP TABLE observations_v1 (n INTEGER)")
            self.read(archive)
            self.assertEqual(inspect_archive_pins(archive.db, [old]),
                dict(supplied=1, matched=1, missing=0, mismatched=0,
                     supplied_pins_matched=True, reference_coverage_verified=False,
                     removal_authorized=False))
            self.assertEqual(archive.db.execute("SELECT COUNT(*) FROM main.observations_v1").fetchone(), (2,))

    def test_missing_and_mismatched_are_distinct(self):
        item = observation()
        with OpportunityArchive(":memory:") as archive:
            archive.record([item])
            pin = self.pin(archive, item)
            self.read(archive)
            report = inspect_archive_pins(archive.db, [
                dict(pin, archive_observation_sha256="0"*64),
                dict(pin, opportunity_key="0"*64)])
            self.assertEqual((report["matched"], report["missing"], report["mismatched"]), (0, 1, 1))
            self.assertIs(report["supplied_pins_matched"], False)
            self.assertIs(report["removal_authorized"], False)

    def test_requires_read_only_transaction_and_valid_unique_bounded_pins(self):
        with OpportunityArchive(":memory:") as archive:
            item = observation()
            archive.record([item])
            pin = self.pin(archive, item)
            with self.assertRaises(ValueError):
                inspect_archive_pins(archive.db, [pin])
            self.read(archive)
            alias = dict(pin, retrieved_at="2026-01-01T19:00:00-05:00")
            for pins in ([], [pin]*101, [pin, alias],
                         [dict(pin, archive_observation_sha256="G"*64)],
                         [dict(pin, extra=True)], [dict(pin, retrieved_at=None)]):
                with self.subTest(size=len(pins)), self.assertRaises(ValueError):
                    inspect_archive_pins(archive.db, pins)

    def test_corrupt_and_duplicate_rows_rejected(self):
        for duplicate in (False, True):
            with self.subTest(duplicate=duplicate), OpportunityArchive(":memory:") as archive:
                item = observation()
                archive.record([item])
                pin = self.pin(archive, item)
                if duplicate:
                    archive.db.execute("ALTER TABLE main.observations_v1 RENAME TO original_observations")
                    archive.db.execute("CREATE TABLE main.observations_v1 AS SELECT * FROM main.original_observations")
                    archive.db.execute("INSERT INTO main.observations_v1 SELECT * FROM main.original_observations")
                else:
                    archive.db.execute("UPDATE main.observations_v1 SET payload=?", ("x"*(MAX_PAYLOAD_BYTES+1),))
                self.read(archive)
                with self.assertRaises(ValueError):
                    inspect_archive_pins(archive.db, [pin])

    def test_over_capacity_rejected(self):
        item = observation()
        with OpportunityArchive(":memory:") as archive:
            archive.record([item])
            pin = self.pin(archive, item)
            archive.record([replace(item, opportunity=replace(item.opportunity,
                retrieved_at=NOW + timedelta(seconds=1)))])
            self.read(archive)
            with patch("nexus_exchange.opportunity_archive.MAX_ROWS", 1):
                with self.assertRaisesRegex(ValueError, "capacity"):
                    inspect_archive_pins(archive.db, [pin])
