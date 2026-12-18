import json
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from threading import Event
from unittest.mock import patch
from desktop import archive_report, export_report, run_logged
from nexus_exchange.event_store import EventStore
from nexus_exchange.opportunity_archive import OpportunityArchive

class DesktopArchiveTests(unittest.TestCase):
    def test_run_reopen_search_export_and_rescreen(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "archive.sqlite3"
            events = EventStore(":memory:")
            try:
                with OpportunityArchive(path) as archive:
                    result = run_logged(events, archive=archive)
                now = datetime.now(timezone.utc)
                report = archive_report(path, now=now, query="SYNTHETIC")
                self.assertEqual(len(report["rows"]), 1)
                self.assertEqual(report["rows"][0]["key"], result[0].observation.opportunity.key)
                self.assertTrue(report["rows"][0]["eligible_for_review"])
                self.assertEqual(report["capacity"], dict(observations_at_least=1,
                    count_exact=True, row_limit=10_000, remaining=9_999, max_batch=100,
                    state="AVAILABLE"))
                self.assertEqual(report["rollover_inventory"], dict(observations_at_least=1,
                    count_exact=True, distinct_release_count=1, additional_observation_count=0,
                    reference_coverage_verified=False, backup_verified=False,
                    removal_authorized=False))
                self.assertEqual(report["rows"][0]["research_queue"][0]["task"], "VERIFY_ORIGINAL")
                filtered = archive_report(path, now=now, query="absent")
                self.assertEqual(filtered["rows"], [])
                self.assertEqual(filtered["capacity"], report["capacity"])
                self.assertEqual(filtered["rollover_inventory"], report["rollover_inventory"])
                later = archive_report(path, now=now+timedelta(days=9))
                self.assertFalse(later["rows"][0]["eligible_for_review"])
                self.assertIn("STALE_OBSERVATION", later["rows"][0]["reasons"])
                self.assertIn(later["rows"][0]["research_queue"][0]["task"], ("CHECK_CLOSURE", "REFRESH_NOTICE"))
                output = Path(directory) / "report.json"
                export_report(output, report)
                self.assertEqual(json.loads(output.read_text(encoding="utf-8")), report)
                self.assertEqual(events.read()[-1]["state"], "succeeded")
            finally:
                events.close()

    def test_halted_task_does_not_archive(self):
        events = EventStore(":memory:")
        stop = Event()
        stop.set()
        try:
            with OpportunityArchive(":memory:") as archive:
                self.assertEqual(run_logged(events, stop, archive), ())
                self.assertEqual(archive.recent(now=datetime.now(timezone.utc)), ())
                self.assertEqual(events.read()[-1]["state"], "cancelled")
        finally:
            events.close()

    def test_archive_error_does_not_report_success(self):
        events = EventStore(":memory:")
        try:
            with OpportunityArchive(":memory:") as archive:
                with patch.object(archive, "record", side_effect=OSError("test")):
                    with self.assertRaises(OSError):
                        run_logged(events, archive=archive)
            self.assertEqual(events.read()[-1]["state"], "failed")
        finally:
            events.close()

    def test_closed_notice_keeps_all_holds_visible_in_home_and_archive(self):
        from desktop import saved_notice_text, archive_check_text
        from nexus_exchange.research_queue import research_queue

        holds = ["DEADLINE_PASSED", "STALE_OBSERVATION", "MISSING_VALUE"]
        row = dict(title="Synthetic notice", source="sam", notice_id="abc",
                   retrieved_at="2026-11-24T00:00:00Z", source_url="https://example.org",
                   blockers=holds)
        archive = dict(reasons=holds, research_queue=research_queue(holds))
        for text in (saved_notice_text(row), archive_check_text(archive)):
            self.assertTrue(text.startswith("Next check — Check the issuer"))
            self.assertIn(", ".join(holds), text)
        self.assertIn("No commercial authority", saved_notice_text(row))
