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
from nexus_exchange.canada_search import notice_url
from nexus_exchange.activity_feed import ActivityFeed, finding_key, with_shortlist
from nexus_exchange.fts_search import notice_url as uk_url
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

    def seed_archive(self, count):
        """Higher-ranked, more recently retrieved editions absent from this cycle."""
        self.now += timedelta(minutes=5)
        report = self.data["canada"]
        with LeadStore(self.directory / "scout-leads.sqlite3") as store:
            for start in range(0, count, 60):
                batch = []
                for n in range(start, min(count, start + 60)):
                    key = f"cb-saved-{n}"
                    batch.append(dict(report["leads"][0], notice_id=key, source_url=notice_url(key),
                                      title=f"Software and digital services CSV sorting {n}",
                                      retrieved_at=self.now.isoformat()))
                inserted = store.record(dict(report, returned=len(batch), leads=batch),
                                        now=self.now, halted=False)
                self.assertEqual(inserted, len(batch))

    def check_returned_before_archive(self, brief):
        rows = brief["shortlist"]
        self.assertEqual(len(rows), 15)
        self.assertEqual(rows[0]["notice_id"], "cb-1")
        self.assertIs(rows[0]["observed_this_cycle"], True)
        self.assertIn("Next check", rows[0]["next_step"])
        self.assertTrue(all(row["observed_this_cycle"] is False for row in rows[1:]))
        self.assertTrue(all("Recheck the source" in row["next_step"] for row in rows[1:]))
        self.assertEqual(brief["external_actions"], 0)
        self.assertEqual(latest(self.directory), brief)
        self.assertEqual(brief["shortlist_scope"], dict(latest=107, evaluated=100,
                                                       returned_latest=1, returned_versions=1))
        self.assertIn("Reviewed 100 of 107 latest notices", engagement.shortlist_summary(brief))
        self.assertIn("7 outside review", engagement.brief_text(brief))
        with LeadStore.open_read_only(self.directory / "scout-leads.sqlite3") as store:
            # The normal historical projection stays newest first and bounded.
            history = store.browse(now=self.now, halted=False)
            self.assertEqual((history["matched"], history["returned"]), (107, 100))
            self.assertNotIn("cb-1", [item["notice_id"] for item in history["leads"]])

    def test_exact_return_survives_both_cutoffs_in_unprofiled_cycle(self):
        self.failed.add("uk_tender")
        self.seed_archive(106)
        self.check_returned_before_archive(self.cycle())
        self.check_returned_before_archive(self.cycle())  # matching duplicate, zero new rows

    def test_profiled_cycle_prioritizes_current_held_row_without_relaxing_hold(self):
        self.seed_archive(106)
        self.data["canada"]["leads"][0]["earliest_deadline_date"] = self.now.date().isoformat()
        with ProfileStore(self.directory / "owner-profile.sqlite3") as profiles:
            profiles.save(profile(sources=["canada"]), halted=False)
        brief = engagement.cycle(self.directory, lambda: False, lambda _: None, starter=True,
                                 starter_fetch=lambda *a, **kw: self.data["canada"], clock=lambda: self.now)
        self.check_returned_before_archive(brief)
        row = brief["shortlist"][0]
        self.assertEqual(row["review"], "SOURCE_REVIEW_REQUIRED")
        self.assertIn("today or earlier", row["next_step"])
        self.assertIn("reopening or extension", row["next_step"])
        self.assertIn("today or earlier", str(with_shortlist([], brief)))
        self.assertIn("today or earlier", engagement.brief_text(brief))

    def test_stale_archive_offers_revalidation_instead_of_task_preparation(self):
        self.data["canada"]["leads"][0].update(title="Digital services CSV sorting",
                                               earliest_deadline_date=None)
        self.cycle()
        self.now += timedelta(hours=25)
        self.failed.add("canada")
        brief = self.cycle()
        row, = [entry for entry in brief["shortlist"] if entry["source"] == "canada"]
        self.assertIs(row["observed_this_cycle"], False)
        self.assertEqual(row["review"], "SOURCE_HELD")
        self.assertIn("over 24 hours old", row["next_step"])
        self.assertIn("fresh, complete source record", row["next_step"])
        self.assertIn("Recheck the source", row["next_step"])
        self.assertIn("Review changed (", self.summary())
        self.assertEqual(brief["external_actions"], 0)

    def test_cycle_groups_keep_profile_scope_and_existing_order_within_group(self):
        self.seed_archive(16)
        path = self.directory / "scout-leads.sqlite3"
        report = self.data["canada"]
        plain = report["leads"][0]
        hinted = dict(plain, notice_id="cb-2", source_url=notice_url("cb-2"),
                      title="Software CSV sorting")
        held = dict(hinted, notice_id="cb-3", source_url=notice_url("cb-3"),
                    earliest_deadline_date=self.now.date().isoformat())
        with LeadStore(path) as store:
            _, returned = store.record(dict(report, returned=3, leads=[held, plain, hinted]),
                                       now=self.now, halted=False, with_observations=True)
            _, other = store.record(self.data["uk_tender"], now=self.now, halted=False,
                                    with_observations=True)
        selected = profile(sources=["canada"])
        rows = engagement.compile_brief(path, selected, None, self.now, lambda: False,
                                        observations=returned | other)
        self.assertEqual([r["notice_id"] for r in rows[:3]], ["cb-2", "cb-1", "cb-3"])
        self.assertTrue(all(r["source"] == "canada" for r in rows))
        self.assertEqual([r["observed_this_cycle"] for r in rows], [True]*3 + [False]*12)
        self.assertEqual(rows[2]["review"], "SOURCE_REVIEW_REQUIRED")
        self.assertEqual(len(rows), 15)
        scoped, scope = engagement.compile_brief(path, selected, None, self.now, lambda: False,
            observations=returned | other, with_scope=True)
        self.assertEqual(scoped, rows)
        self.assertEqual(scope, dict(latest=19, evaluated=19, returned_latest=3, returned_versions=3))

    def test_many_exact_returns_explain_both_limits_and_survive_restore(self):
        self.failed.add("uk_tender")
        self.seed_archive(106)
        report = self.data["canada"]
        template = report["leads"][0]
        rows = [dict(template, notice_id=f"cb-new-{i}", source_url=notice_url(f"cb-new-{i}"))
                for i in range(20)]
        report.update(leads=rows, returned=len(rows))
        brief = self.cycle()
        self.assertEqual(len(brief["shortlist"]), 15)
        self.assertTrue(all(r["observed_this_cycle"] for r in brief["shortlist"]))
        scope = dict(latest=126, evaluated=100, returned_latest=20, returned_versions=20)
        self.assertEqual(brief["shortlist_scope"], scope)
        self.assertIn("5 exact returns outside shortlist", engagement.shortlist_summary(brief))
        self.assertIn("26 outside review", engagement.brief_text(brief))
        self.assertEqual(brief["external_actions"], 0)
        again = self.cycle()
        self.assertEqual(sum(row["saved"] for row in again["sources"]), 0)
        self.assertEqual(again["shortlist_scope"], scope)
        backup, restored = self.root / "backup", self.root / "restored"
        pin = create_backup(self.directory, backup, confirmed=True, build_id="d"*40)["manifest_sha256"]
        restore_backup(backup, restored, confirmed=True, expected_manifest_sha256=pin)
        verify_restored_state(backup, restored, confirmed=True, expected_manifest_sha256=pin)
        self.assertEqual(latest(restored), again)
        self.assertIn("No changes", self.summary(restored))
        self.assertIn("5 exact returns outside shortlist", engagement.brief_text(latest(restored)))

    def test_more_exact_returns_than_review_slots_are_counted_before_both_limits(self):
        for source in ("uk_tender", "canada"):
            report = self.data[source]
            template = report["leads"][0]
            rows = []
            for index in range(1, 61):
                if source == "canada":
                    key = f"cb-exact-{index}"
                    rows.append(dict(template, notice_id=key, source_url=notice_url(key)))
                else:
                    key = f"{index:06d}-2026"
                    rows.append(dict(template, notice_id=key, source_url=uk_url(key),
                                     ocid=f"ocds-h6vhtk-test-{index}"))
            report.update(leads=rows, returned=len(rows))
        brief = self.cycle()
        self.assertEqual(brief["shortlist_scope"], dict(latest=120, evaluated=100,
                                                       returned_latest=120, returned_versions=120))
        self.assertTrue(all(r["observed_this_cycle"] for r in brief["shortlist"]))
        with closing(sqlite3.connect(self.directory / "events.sqlite3")) as db:
            activity = ActivityFeed(db).snapshot()
        stage, = [item for item in activity if item[0] == brief["cycle_id"] + "/brief"]
        for text in (stage[3], engagement.brief_text(brief), engagement.shortlist_summary(brief)):
            self.assertIn("20 outside review (20 exact returns)", text)
            self.assertIn("105 exact returns outside shortlist", text)
        self.assertEqual(brief["external_actions"], 0)

    def test_failed_sources_with_no_saved_notices_have_zero_review_counts(self):
        self.failed.update(self.data)
        brief = self.cycle()
        self.assertEqual(brief["shortlist_scope"], dict(latest=0, evaluated=0,
                                                       returned_latest=0, returned_versions=0))
        self.assertEqual(brief["status"], "Sources unavailable")
        self.assertIn("Reviewed 0 of 0 latest notices", engagement.shortlist_summary(brief))

    def test_full_list_turnover_after_outage_and_held_return(self):
        self.failed.add("uk_tender")
        self.seed_archive(106)
        first = self.cycle()
        repeat = self.cycle()
        self.assertEqual(first["shortlist"], repeat["shortlist"])
        self.assertIn("No changes", self.summary())
        self.failed.add("canada")
        failed = self.cycle()
        self.assertEqual(failed["shortlist_scope"]["returned_latest"], 0)
        self.assertIn("15 archive only", engagement.shortlist_summary(failed))
        self.assertNotIn("cb-1", [r["notice_id"] for r in failed["shortlist"]])
        for label in ("Left shortlist (1)", "Added to shortlist (1)", "does not prove"):
            self.assertIn(label, self.summary())
        self.failed.remove("canada")
        self.now += timedelta(minutes=1)
        self.data["canada"]["leads"][0].update(retrieved_at=self.now.isoformat(),
                                               earliest_deadline_date=self.now.date().isoformat())
        restored = self.cycle()
        self.assertEqual(restored["shortlist"][0]["notice_id"], "cb-1")
        self.assertEqual(restored["shortlist"][0]["review"], "SOURCE_HELD")
        self.assertIn("Left shortlist (1)", self.summary())
        self.assertIn("Added to shortlist (1)", self.summary())
        self.assertEqual(restored["external_actions"], 0)

    def test_missing_committed_observation_stops_shortlist_without_exposing_contents(self):
        self.failed.add("uk_tender")
        original = engagement.compile_brief
        def lose_observation(path, *args, **kwargs):
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("DELETE FROM scout_observations_v1")
            return original(path, *args, **kwargs)
        with patch.object(engagement, "compile_brief", side_effect=lose_observation):
            brief = self.cycle()
        self.assertFalse(brief["shortlist_available"])
        self.assertEqual(brief["shortlist"], [])
        self.assertNotIn("shortlist_scope", brief)
        self.assertEqual(engagement.shortlist_summary(brief), "Shortlist unavailable")
        self.assertEqual(brief["status"], "Research needs attention")
        self.assertEqual(brief["external_actions"], 0)

    def test_malformed_scope_is_never_reported_as_verified_or_silently_recomputed(self):
        brief = self.cycle()
        base = brief["shortlist_scope"]
        for change in (None, {}, dict(base, latest=True), dict(base, latest=10001),
                       dict(base, evaluated=1), dict(base, returned_latest=3),
                       dict(base, returned_versions=4), dict(base, returned_versions=1),
                       dict(base, returned_latest=1), dict(base, other="PRIVATE")):
            with self.subTest(scope=change):
                text = engagement.shortlist_summary(dict(brief, shortlist_scope=change))
                self.assertIn("Review counts unavailable", text)
                self.assertNotIn("Reviewed", text)
                self.assertNotIn("PRIVATE", text)
        wrong = deepcopy(brief)
        wrong["shortlist"][0]["observed_this_cycle"] = False
        self.assertIn("Review counts unavailable", engagement.shortlist_summary(wrong))
        self.assertNotIn("returned this cycle", engagement.shortlist_summary(wrong))
        legacy = dict(brief)
        legacy.pop("shortlist_scope")
        self.assertEqual(engagement.shortlist_summary(legacy),
                         "Shortlisted 2 · 2 returned this cycle · 0 archive only")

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

        self.assertEqual(brief["shortlist_scope"], dict(latest=2, evaluated=2,
                                                       returned_latest=1, returned_versions=2))
        self.assertIn("1 older version returned", engagement.brief_text(brief))
        self.assertNotIn("outside shortlist", engagement.shortlist_summary(brief))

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
