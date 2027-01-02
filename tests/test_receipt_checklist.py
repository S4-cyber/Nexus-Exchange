"""Receipt-to-checklist boundaries, using only owned synthetic search results."""
import copy
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from nexus_exchange import sam_search
from nexus_exchange.checklist_store import context_for
from nexus_exchange.discovery_history import review_receipt
from nexus_exchange.lead_store import LeadStore, ResultChangedError
from nexus_exchange.operator_capabilities import CSV_ID
from nexus_exchange.owner_profile import ProfileStore, profile_revision
from nexus_exchange.scout_discovery import build_plan, resolve_query
from nexus_exchange.scout_review import resolve_receipt_notice
import test_sam_search as sam
from test_scout_discovery import NOW, profile


class ReceiptChecklistTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.path = self.directory / "scout-leads.sqlite3"
        self.profile = profile(sources=["sam"])
        plan = build_plan(self.profile, CSV_ID, now=NOW, halted=False)
        option = next(x["option_id"] for x in plan["options"] if x["procurement_type"] == "k")
        _, query = resolve_query(plan, option, self.profile, now=NOW, halted=False)
        self.response = sam_search.search(query, sam.KEY, approved=True, halt_check=lambda: False,
            clock=lambda: NOW, transport=Mock(return_value=(200, sam.page([sam.notice(), sam.notice(2)]))))
        with LeadStore(self.path) as store:
            store.record(self.response, now=NOW, halted=False, discovery=dict(
                plan=plan, option_id=option, profile=self.profile, started_at=NOW, task_id="1"*32))
            row = store.search_history(now=NOW, halted=False)["rows"][0]
            self.report = review_receipt(store.db, row["task_id"], row["receipt_sha256"], now=NOW, halted=False)

    def resolve(self, index=0, *, now=NOW, halted=False):
        return resolve_receipt_notice(self.directory, self.report, index, now=now, halted=halted)

    def test_each_number_opens_the_displayed_identity_read_only(self):
        original = self.path.read_bytes()
        for i in range(2):
            row = self.resolve(i)
            observation = self.report["observations"][i]
            for key in ("source", "key", "notice_id", "retrieved_at", "observation_sha256", "title", "source_url"):
                self.assertEqual(row[key], observation[key])
            self.assertIsNone(context_for(row)["profile_revision"])
            self.assertIs(row["execution_eligible"], False)
            self.assertIn("HISTORICAL_OBSERVATION_REVALIDATION_REQUIRED", observation["blockers"])
        self.assertEqual(list(self.directory.iterdir()), [self.path])
        self.assertEqual(self.path.read_bytes(), original)

    def test_uses_current_preferences_and_recomputes_age(self):
        with ProfileStore(self.directory / "owner-profile.sqlite3") as profiles:
            profiles.save(self.profile, halted=False)
        row = self.resolve(now=NOW + timedelta(days=2))
        self.assertEqual(context_for(row)["profile_revision"], profile_revision(self.profile))
        self.assertIn("OBSERVATION_STALE", row["blockers"])

    def test_rejects_bad_selection_and_unknown_halt(self):
        for index in (-1, 2, False, 0.0, "1", None):
            with self.subTest(index=index), self.assertRaises(ValueError):
                self.resolve(index)
        for halt in (True, None):
            with self.assertRaises(PermissionError):
                self.resolve(halted=halt)

    def test_rechecks_display_and_durable_receipt(self):
        for key in ("task_id", "receipt_sha256", "title", "latest_state", "notice_id", "observation_sha256"):
            target = self.report if key in self.report else self.report["observations"][0]
            original = target[key]
            target[key] = "0"*len(original)
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.resolve()
            target[key] = original
        with LeadStore(self.path) as store:
            store.db.execute("DELETE FROM scout_search_receipts_v1")
        with self.assertRaises(ValueError):
            self.resolve()

    def test_later_and_future_editions_never_replace_selected_record(self):
        newer = copy.deepcopy(self.response)
        later = NOW + timedelta(minutes=1)
        for item in newer["leads"]:
            item["retrieved_at"] = later.isoformat()
        with LeadStore(self.path) as store:
            store.record(newer, now=later, halted=False)
        for clock in (NOW, later):
            with self.subTest(clock=clock), self.assertRaises(ResultChangedError):
                self.resolve(now=clock)

    def test_archive_loss_does_not_initialize_a_new_store(self):
        self.path.rename(self.directory / "moved")
        with self.assertRaises(ResultChangedError):
            self.resolve()
        self.assertFalse(self.path.exists())

    def test_a_new_edition_of_one_result_does_not_block_the_other(self):
        newer = copy.deepcopy(self.response)
        later = NOW + timedelta(minutes=1)
        selected = self.resolve(0)
        unchanged = self.resolve(1)
        for item in newer["leads"]:
            if item["notice_id"] == selected["notice_id"]:
                item["retrieved_at"] = later.isoformat()
        with LeadStore(self.path) as store:
            store.record(newer, now=later, halted=False)
        with self.assertRaises(ResultChangedError):
            self.resolve(0, now=later)
        self.assertEqual(self.resolve(1, now=later), unchanged)
