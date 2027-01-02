"""Owner notes and transient notice holds must be reviewed together."""
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from nexus_exchange.checklist_store import ChecklistStore, context_for
from nexus_exchange.lead_store import LeadStore, ResultChangedError
from nexus_exchange.scout_review import (qualification_progress, require_review_snapshot,
                                          resolve_saved_notice, review_snapshot)
from test_lead_process_scope import fts, fts_report, NOW, OCID
from test_owner_profile import profile


class QualificationTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "scout-leads.sqlite3"
        self.notes = ChecklistStore(self.root / "scout-todo.sqlite3")
        self.addCleanup(self.notes.__exit__)
        self.record(1, "08", OCID)
        with LeadStore(self.path) as store:
            self.row = store.browse(now=NOW, halted=False)["leads"][0]
        self.expected = review_snapshot(self.row)
        self.key = context_for(self.row)
        self.initial = self.notes.load(self.key, halted=False)

    def record(self, number, hour, ocid):
        row = fts.release(number, ocid=ocid, date=f"2026-11-24T{hour}:00:00Z")
        with LeadStore(self.path) as store:
            store.record(fts_report(row), now=NOW, halted=False)

    def fresh(self, now=NOW):
        return resolve_saved_notice(self.root, self.key, now=now, halted=False)

    def save(self, data, index, state="evidence_noted", **options):
        return self.notes.save(self.key, data["tasks"][index]["key"], state, "private owner reference",
                               expected_revision=data["revision"], now=NOW, halted=False, **options)

    def test_followup_first_and_no_private_reference(self):
        saved = self.save(self.initial, 1, "needs_followup")
        saved = self.save(saved, 2)
        progress = qualification_progress(self.row, saved)
        self.assertEqual(progress["next_key"], saved["tasks"][1]["key"])
        self.assertEqual(progress["pending"], saved["total"]-2)
        self.assertEqual(progress["needs_followup"], 1)
        self.assertEqual(progress["evidence_noted"], 1)
        self.assertIn("1 follow-up", progress["text"])
        self.assertIn("Next check", progress["text"])
        self.assertNotIn("private owner", str(progress))
        saved = self.save(saved, 1)
        self.assertEqual(qualification_progress(self.row, saved)["next_key"], saved["tasks"][0]["key"])

    def test_all_references_still_need_independent_review(self):
        saved = self.initial
        for index in range(saved["total"]):
            saved = self.save(saved, index)
        progress = qualification_progress(self.row, saved)
        self.assertIsNone(progress["next_key"])
        self.assertIn("Independent verification pending", progress["text"])
        self.assertIn("Next check", progress["text"])
        self.assertGreater(progress["hold_count"], 0)
        for flag in ("independent_verification_complete", "execution_eligible", "external_authority"):
            self.assertIs(progress[flag], False)

    def test_mixed_scope_and_inconsistent_tasks_rejected(self):
        for change in ("context", "instruction", "state", "count", "missing", "authority", "verified"):
            data = deepcopy(self.initial)
            task = data["tasks"][0]
            if change == "context":
                data["context"]["lead_key"] = "f"*64
            elif change == "instruction":
                task["instruction"] = "untrusted text"
            elif change == "state":
                task["state"] = "verified"
            elif change == "count":
                data["evidence_noted"] = True
            elif change == "missing":
                data["tasks"].pop()
            elif change == "authority":
                data["execution_eligible"] = True
            else:
                task["independently_verified"] = True
            with self.subTest(change=change), self.assertRaises(ValueError):
                qualification_progress(self.row, data)

    def test_profile_specific_checks_remain_separate(self):
        with LeadStore(self.path) as store:
            lead = store.browse(now=NOW, profile=profile(), halted=False)["leads"][0]
        current = self.notes.load(context_for(lead), halted=False)
        self.assertEqual(qualification_progress(lead, current)["pending"], 9)
        with self.assertRaises(ResultChangedError):
            require_review_snapshot(lead, self.expected)
        with self.assertRaises(ValueError):
            qualification_progress(lead, self.initial)

    def test_later_uk_release_inside_transaction_rolls_back(self):
        saved = self.save(self.initial, 0)
        def changed():
            self.assertTrue(self.notes.db.in_transaction)
            self.record(2, "09", OCID)
            return require_review_snapshot(self.fresh(), self.expected)
        with self.assertRaises(ResultChangedError):
            self.save(saved, 1, before_commit=changed)
        self.assertFalse(self.notes.db.in_transaction)
        self.assertEqual(saved, self.notes.load(self.key, halted=False))
        latest = self.fresh()
        self.assertEqual(context_for(latest), self.key)
        self.assertIn("LATER_UK_EVENT_IN_ARCHIVE", latest["blockers"])
        reopened = review_snapshot(latest)
        self.assertTrue(require_review_snapshot(self.fresh(), reopened))
        self.assertIn("Later UK release", qualification_progress(latest, saved)["text"])

    def test_time_and_ambiguous_process_change_without_new_edition(self):
        self.row["blockers"].append("OBSERVATION_STALE")
        older = self.fresh(NOW + timedelta(days=2))
        self.assertIn("OBSERVATION_STALE", older["blockers"])
        with self.assertRaises(ResultChangedError):
            require_review_snapshot(older, self.expected)
        self.record(2, "08", OCID)
        with self.assertRaises(ResultChangedError):
            require_review_snapshot(self.fresh(), self.expected)

    def test_unrelated_process_does_not_invalidate_notes(self):
        self.record(3, "09", "ocds-abc123-other")
        saved = self.save(self.initial, 0, before_commit=lambda: require_review_snapshot(self.fresh(), self.expected))
        self.assertEqual(saved["evidence_noted"], 1)

    def test_halt_unknown_or_error_in_final_check_rolls_back(self):
        def halted():
            raise PermissionError("Research stopped")
        for guard in (lambda: False, lambda: None, lambda: 1, halted):
            with self.assertRaises(PermissionError):
                self.save(self.initial, 0, before_commit=guard)
            self.assertEqual(self.notes.load(self.key, halted=False), self.initial)
