"""End-to-end Scout briefs over owned, offline adapter fixtures."""
from contextlib import closing
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from nexus_exchange import engagement
from nexus_exchange.activity_feed import finding_key, with_shortlist
from nexus_exchange.cycle_history import KEEP_CYCLES, CycleHistory, latest
from nexus_exchange.cycle_journal import comparison
from nexus_exchange.database_backup import create_backup, restore_backup, verify_restored_state
from nexus_exchange.engagement_reports import EngagementReports
from nexus_exchange.event_store import read_projection
from nexus_exchange.lead_store import LeadStore
from nexus_exchange.owner_profile import ProfileStore
from nexus_exchange.runtime_guard import RuntimeGuard
from nexus_exchange.shortlist_review import observation_label
from test_lead_store import NOW, reports
from test_owner_profile import profile


class ShortlistChangeTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.directory = self.root / "owned"
        self.now = NOW
        self.data = dict(zip(("sam", "ted", "uk_tender", "canada"), reports()))
        self.failed = set()
        with RuntimeGuard(self.directory, clock=lambda: self.now):
            pass

    def search(self, source, *_args):
        if source in self.failed:
            raise OSError("private source error")
        return self.data[source]

    def cycle(self):
        return engagement.cycle(self.directory, lambda: False, lambda _: None,
                                default_search=self.search, clock=lambda: self.now)

    def summary(self, directory=None):
        directory = directory or self.directory
        selected = latest(directory)
        with closing(sqlite3.connect(directory / "events.sqlite3")) as db:
            archive = CycleHistory(db)
            prior_key = archive.earlier(selected)[0][0]
            return comparison(selected, archive.read(prior_key), read_projection(db)["history"])

    def test_duplicates_are_returned_but_failed_source_is_archive_only(self):
        one = self.cycle()
        two = self.cycle()
        self.assertEqual(sum(s["saved"] for s in two["sources"]), 0)
        self.assertEqual(one["shortlist"], two["shortlist"])
        self.assertIn("2 returned this cycle", engagement.shortlist_summary(two))
        self.failed.add("canada")
        current = self.cycle()
        self.assertEqual(current["status"], "Partial coverage")
        flags = {r["source"]: r["observed_this_cycle"] for r in current["shortlist"]}
        self.assertEqual(flags, {"uk_tender": True, "canada": False})
        self.assertIn("1 archive only", engagement.shortlist_summary(current))
        self.assertIn("Archive only", engagement.brief_text(current))
        self.assertIn("Archive only", str(with_shortlist([], current)))
        self.assertIn("Now archive only (1)", self.summary())
        self.assertNotIn("private source error", self.summary())
        self.assertEqual(current["external_actions"], 0)

    def test_older_returned_version_does_not_refresh_newer_archived_lead(self):
        self.now += timedelta(minutes=10)
        newer = deepcopy(self.data["canada"])
        newer["leads"][0]["retrieved_at"] = self.now.isoformat()
        with LeadStore(self.directory / "scout-leads.sqlite3") as store:
            store.record(newer, now=self.now, halted=False)
        brief = self.cycle()
        row, = [item for item in brief["shortlist"] if item["source"] == "canada"]
        self.assertIs(row["observed_this_cycle"], False)
        self.assertIn("1 archive only", engagement.shortlist_summary(brief))

    def test_selected_profile_uses_same_observation_binding(self):
        with ProfileStore(self.directory / "owner-profile.sqlite3") as profiles:
            profiles.save(profile(sources=["canada"]), halted=False)
        with patch.object(engagement, "search_starter", side_effect=AssertionError("no network")):
            brief = engagement.cycle(self.directory, lambda: False, lambda _: None,
                                     starter=True, starter_fetch=lambda *a, **kw: self.data["canada"],
                                     clock=lambda: self.now)
        row, = brief["shortlist"]
        self.assertTrue(row["observed_this_cycle"])
        self.assertEqual(row["source"], "canada")
        self.assertEqual(brief["external_actions"], 0)

    def test_delta_survives_closed_backup_and_halted_restore(self):
        self.failed.add("canada")
        first = self.cycle()
        self.failed.clear()
        second = self.cycle()
        comparison_before = self.summary()
        self.assertIn("Added to shortlist (1)", comparison_before)
        self.assertIn("CanadaBuys", comparison_before)
        backup, restored = self.root / "backup", self.root / "restored"
        pin = create_backup(self.directory, backup, confirmed=True, build_id="a"*40)["manifest_sha256"]
        restore_backup(backup, restored, confirmed=True, expected_manifest_sha256=pin)
        verify_restored_state(backup, restored, confirmed=True, expected_manifest_sha256=pin)
        self.assertEqual(latest(restored), second)
        self.assertEqual(self.summary(restored), comparison_before)
        with RuntimeGuard(restored, clock=lambda: self.now) as guard:
            self.assertTrue(guard.is_set())
            history = CycleHistory(guard.events.db)
            self.assertEqual(history.read(history.earlier(second)[0][0]), first)

    def test_no_comparison_for_tampering_missing_middle_or_unavailable_shortlist(self):
        first = self.cycle()
        second = self.cycle()
        third = self.cycle()
        with patch.object(engagement, "compile_brief", side_effect=ValueError("private")):
            held = self.cycle()
        with closing(sqlite3.connect(self.directory / "events.sqlite3")) as db:
            history = read_projection(db)["history"]
        for current, prior in [(third, first), (second, third), (third, third),
                               (dict(third, shortlist=[]), second), (held, third),
                               (third, dict(second, cycle_id=None))]:
            with self.subTest(current=current.get("status")):
                self.assertIn("Comparison unavailable", comparison(current, prior, history))
        self.assertNotIn("Comparison unavailable", comparison(third, second, history))

    def test_pinned_comparison_refreshes_when_only_prior_entry_breaks(self):
        self.cycle()
        self.failed.add("canada")
        self.cycle()
        current = self.cycle()
        with closing(sqlite3.connect(self.directory / "events.sqlite3")) as db:
            reports = EngagementReports.__new__(EngagementReports)
            reports.history = CycleHistory(db)
            reports.text, reports.detail, reports.listing = Mock(), Mock(), Mock()
            reports.listing.get_children.return_value = ()
            reports.pickers, reports.pinned = [], None
            reports.choice = Mock()
            reports.choice.get.side_effect = lambda: reports.choice.set.call_args.args[0]
            reports.update_cycles(current)
            reports.choice.set(reports.labels[1])
            reports.select_cycle()
            selected, prior = reports.keys[1:]
            self.assertIn("Now archive only", reports.text.insert.call_args.args[1])
            reports.text.insert.reset_mock()
            reports.update_cycles(current)
            reports.text.insert.assert_not_called()
            db.execute("UPDATE cycle_briefs SET body=? WHERE digest=?", (b"{}", prior))
            reports.update_cycles(current)
            self.assertEqual(reports.pinned, selected)
            reports.text.insert.assert_called_once()
            text = reports.text.insert.call_args.args[1]
            self.assertIn("Comparison unavailable", text)
            self.assertNotIn("Now archive only", text)

    def test_conflicting_activity_and_incomplete_provenance_do_not_imply_a_match(self):
        brief = self.cycle()
        row = brief["shortlist"][0]
        other = (finding_key(row["source"], row["notice_id"]), "Finding", "Other edition",
                 "Other deadline\n" + row["url"], brief["finished"])
        merged = with_shortlist([other], brief)
        self.assertIn(other, merged)
        selected, = [item for item in merged if item[2] == row["title"]]
        self.assertNotIn("Other deadline", selected[3])
        for stamp in (None, "bad time", "2026-09-01T10:00:00"):
            row["retrieved_at"] = stamp
            self.assertIn("Cycle match unknown", observation_label(row))
            self.assertIn("cycle match unknown", engagement.shortlist_summary(brief))

    def test_fresh_return_with_changed_title_does_not_duplicate_identity(self):
        self.cycle()
        self.failed.add("canada")
        self.cycle()
        self.failed.clear()
        self.now += timedelta(minutes=1)
        self.data["canada"]["leads"][0].update(title="Revised research requirements",
                                               retrieved_at=self.now.isoformat())
        brief = self.cycle()
        self.assertIn("2 returned this cycle", engagement.shortlist_summary(brief))
        summary = self.summary()
        self.assertIn("Returned again (1)", summary)
        self.assertIn("Review changed (1)", summary)
        self.assertIn("Revised research requirements", summary)
        self.assertNotIn("Added to shortlist", summary)

    def test_repeat_and_interrupted_rotation_preserve_order_in_restored_snapshot(self):
        with RuntimeGuard(self.directory, clock=lambda: self.now) as guard:
            history = CycleHistory(guard.events.db)
            def publish(index):
                history.publish(self.directory, dict(format="nexus-engagement-brief-v1",
                    finished=self.now.isoformat(), status="Completed", notes=[str(index)],
                    sources=[], shortlist=[], jobs=dict(produced=0, existing=0, held=0, full=False),
                    external_actions=0), lambda: None)
            for index in range(KEEP_CYCLES):
                publish(index)
            publish(0)
            with patch("nexus_exchange.cycle_history.os.replace", side_effect=OSError("busy")):
                with self.assertRaises(OSError):
                    publish(100)
            publish(100)
            publish(101)
        backup, restored = self.root / "backup", self.root / "restored"
        pin = create_backup(self.directory, backup, confirmed=True, build_id="b"*40)["manifest_sha256"]
        restore_backup(backup, restored, confirmed=True, expected_manifest_sha256=pin)
        verify_restored_state(backup, restored, confirmed=True, expected_manifest_sha256=pin)
        with RuntimeGuard(restored, clock=lambda: self.now) as guard:
            self.assertTrue(guard.is_set())
            history = CycleHistory(guard.events.db)
            current = latest(restored)
            self.assertEqual(current["notes"], ["101"])
            self.assertEqual([history.read(key)["notes"][0] for key, _, _ in history.earlier(current)],
                             ["100", "0"] + [str(i) for i in range(KEEP_CYCLES - 1, 2, -1)])
