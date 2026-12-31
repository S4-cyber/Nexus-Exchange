"""Open a verified Scout shortlist from Reports with isolated adapter fixtures."""
from copy import deepcopy
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import tkinter as tk
import unittest

from nexus_exchange import cycle_history, engagement, scout_review
from nexus_exchange.checklist_store import context_for
from nexus_exchange.engagement_reports import EngagementReports
from nexus_exchange.lead_store import LeadStore, ResultChangedError
from nexus_exchange.owner_profile import ProfileStore, profile_revision
from nexus_exchange.runtime_guard import RuntimeGuard
from test_lead_store import NOW, reports
from test_owner_profile import profile


class BriefNoticeTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name) / "owned"
        self.data = dict(zip(("sam", "ted", "uk_tender", "canada"), reports()))
        with RuntimeGuard(self.directory, clock=lambda: NOW):
            pass
        self.first = self.cycle()
        self.digest = sha256(cycle_history.encode(self.first)).hexdigest()
        db = sqlite3.connect(self.directory / "events.sqlite3")
        self.addCleanup(db.close)
        self.history = cycle_history.CycleHistory(db)

    def cycle(self, now=NOW):
        return engagement.cycle(self.directory, lambda: False, lambda _: None,
                                default_search=lambda source, *_: self.data[source], clock=lambda: now)

    def open_row(self, index=0, **options):
        args = dict(digest=self.digest, pinned=None, now=NOW, halted=False)
        args.update(options)
        return scout_review.resolve_brief_notice(self.directory, self.history, index, **args)

    def test_latest_rechecks_deadline_and_preferences_without_writing(self):
        before = {p.name: p.read_bytes() for p in self.directory.glob("*.sqlite3")}
        lead = self.open_row()
        self.assertEqual(lead["notice_id"], "cb-1")
        self.assertEqual(lead["observation_sha256"], self.first["shortlist"][0]["observation_sha256"])
        self.assertIsNone(context_for(lead)["profile_revision"])
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.directory.glob("*.sqlite3")})
        with ProfileStore(self.directory / "owner-profile.sqlite3") as store:
            store.save(profile(), halted=False)
        later = self.open_row(now=NOW + timedelta(days=90))
        self.assertEqual(context_for(later)["profile_revision"], profile_revision(profile()))
        self.assertIn("OBSERVATION_STALE", later["blockers"])
        self.assertIn("REPORTED_DEADLINE_DATE_PASSED_OR_TODAY", later["blockers"])
        self.assertIs(later["external_authority"], False)
        self.assertIs(later["execution_eligible"], False)

    def test_opening_details_uses_current_profile_and_rechecks_it_before_handoff(self):
        home = scout_review.resolve_notice_details(self.directory, "canada", "cb-1", now=NOW, halted=False)
        self.assertEqual(home, self.open_row())
        path = self.directory / "owner-profile.sqlite3"
        self.assertFalse(path.exists())
        with ProfileStore(path) as profiles:
            profiles.save(profile(), halted=False)
        with self.assertRaises(ResultChangedError):
            scout_review.resolve_saved_notice(self.directory, context_for(home), now=NOW, halted=False)
        updated = scout_review.resolve_notice_details(self.directory, "canada", "cb-1", now=NOW, halted=False)
        self.assertEqual(context_for(updated)["profile_revision"], profile_revision(profile()))

    def test_rotation_requires_rereading_the_displayed_digest_and_journal(self):
        self.cycle()
        with self.assertRaises(ResultChangedError):
            self.open_row()
        self.assertEqual(self.open_row(1, pinned=self.digest)["source"], "uk_tender")
        with self.history.db as db:
            db.execute("UPDATE cycle_briefs SET body=?", (b"{}",))
        with self.assertRaises(ValueError):
            self.open_row(pinned=self.digest)
        changed = deepcopy(self.first)
        changed["shortlist"][0]["title"] = "Swapped label"
        body = cycle_history.encode(changed)
        (self.directory / cycle_history.BRIEF).write_bytes(body)
        with self.assertRaises(ValueError):
            self.open_row(digest=sha256(body).hexdigest())

    def test_same_id_and_title_do_not_substitute_a_new_observation(self):
        later = NOW + timedelta(minutes=30)
        report = self.data["canada"]
        report["leads"][0]["retrieved_at"] = later.isoformat()
        with LeadStore(self.directory / "scout-leads.sqlite3") as store:
            store.record(report, now=later, halted=False)
        with self.assertRaises(ResultChangedError):
            self.open_row(now=later)
        self.assertEqual(self.open_row(1, now=later)["source"], "uk_tender")

    def test_no_inferred_selection_and_no_storage_recreation(self):
        for index in (True, -1, 2, "0"):
            with self.subTest(index=index), self.assertRaises(ValueError):
                self.open_row(index)
        for halted in (True, None, 0):
            with self.subTest(halted=halted), self.assertRaises(PermissionError):
                self.open_row(halted=halted)
        archive = self.directory / "scout-leads.sqlite3"
        archive.rename(self.directory / "held.sqlite3")
        with self.assertRaises(ResultChangedError):
            self.open_row()
        self.assertFalse(archive.exists())

    def test_reports_reselects_per_cycle_and_withholds_changed_notice(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("A display is required for the Reports controls")
        self.addCleanup(root.destroy)
        root.withdraw()
        blocked = [True]
        opened = []
        panel = EngagementReports(root, lambda _: None, self.history,
                                  directory=self.directory, blocked=lambda: blocked[0],
                                  open_notice=opened.append)
        panel.update_cycles(self.first)
        picker = panel.notices
        self.assertIn("Synthetic software", picker.choice["values"][0])
        self.assertTrue(picker.button.instate(["disabled"]))
        picker.choice.current(0)
        picker.choice.event_generate("<<ComboboxSelected>>")
        picker.button.invoke()
        self.assertEqual(opened, [])
        blocked[0] = False
        picker.button.invoke()
        self.assertEqual([item["notice_id"] for item in opened], ["cb-1"])
        panel.update_cycles(self.cycle())
        picker.selected()  # A queued event from the last report cannot select a new notice.
        self.assertTrue(picker.button.instate(["disabled"]))
        self.assertNotIn(picker.choice.get(), picker.choice["values"])
        panel.choice.set(panel.labels[1])
        panel.select_cycle()
        picker.choice.current(0)
        picker.choice.event_generate("<<ComboboxSelected>>")
        with self.history.db as db:
            db.execute("UPDATE cycle_briefs SET body=?", (b"{}",))
        picker.button.invoke()
        self.assertEqual(len(opened), 1)
        self.assertIn("refresh", picker.status.cget("text").lower())
        panel.select_cycle()
        self.assertTrue(picker.button.instate(["disabled"]))
        self.assertEqual(picker.choice.get(), "")
        self.assertFalse(picker.choice["values"])
