"""A structurally healthy database can still contain broken review history."""
import hashlib
import sqlite3
import unittest
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from nexus_exchange import database_backup as backup, sam_search
from nexus_exchange.checklist_store import ChecklistStore, context_for
from nexus_exchange.lead_store import LeadStore, _digest, _json
from nexus_exchange.operator_capabilities import CSV_ID
from nexus_exchange.owner_profile import ProfileStore
from nexus_exchange.runtime_guard import RuntimeGuard
from nexus_exchange.scout_discovery import build_plan, resolve_query
from test_scout_discovery import NOW, profile
import test_sam_search as sam


class ScoutBackupTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.data, self.copy, self.dest = (root / name for name in ("data", "backup", "restore"))
        with RuntimeGuard(self.data) as guard:
            guard.resume()
            declared = profile()
            with ProfileStore(self.data / "owner-profile.sqlite3") as store:
                store.save(declared, halted=False)
            plan = build_plan(declared, CSV_ID, now=NOW, halted=False)
            option = next(r for r in plan["options"] if r["source"] == "sam")
            _, query = resolve_query(plan, option["option_id"], declared, now=NOW, halted=False)
            result = sam_search.search(query, sam.KEY, approved=True, halt_check=lambda: False,
                clock=lambda: NOW, transport=Mock(return_value=(200, sam.page([sam.notice()]))))
            discovery = dict(plan=plan, option_id=option["option_id"], profile=declared,
                             started_at=NOW, task_id="1"*32)
            with LeadStore(self.data / "scout-leads.sqlite3") as store:
                store.record(result, now=NOW, discovery=discovery, halted=False)
                self.context = context_for(store.browse(now=NOW, halted=False, profile=declared)["leads"][0])
                later = NOW + timedelta(hours=1)
                result["leads"][0]["retrieved_at"] = later.isoformat()
                store.record(result, now=later, halted=False)
            with ChecklistStore(self.data / "scout-todo.sqlite3") as store:
                store.save(self.context, "source", "evidence_noted", "Synthetic note", now=NOW,
                           expected_revision=None, halted=False)
            with ProfileStore(self.data / "owner-profile.sqlite3") as store:
                store.save(profile(hours_per_week=17), halted=False)

    def edit(self, name, sql, values=(), *, root=None):
        with closing(sqlite3.connect((root or self.data) / (name + ".sqlite3"))) as db:
            self.assertGreater(db.execute(sql, values).rowcount, 0)
            db.commit()
            self.assertEqual(db.execute("PRAGMA quick_check").fetchall(), [("ok",)])

    def reject(self):
        before = {p.name: p.read_bytes() for p in self.data.iterdir()}
        for version in (None, "a"*40):
            with self.subTest(build=version), self.assertRaises(ValueError):
                backup.create_backup(self.data, self.copy, confirmed=True, build_id=version)
            self.assertFalse(self.copy.exists())
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.data.iterdir()})

    def test_older_edition_and_previous_profile_remain_recoverable(self):
        manifest = backup.create_backup(self.data, self.copy, confirmed=True, build_id="b"*40)
        options = dict(confirmed=True, expected_manifest_sha256=manifest["manifest_sha256"])
        backup.restore_backup(self.copy, self.dest, **options)
        self.assertTrue(backup.verify_restored_state(self.copy, self.dest, **options)
                        ["exact_restored_state_verified"])
        with RuntimeGuard(self.dest) as guard:
            self.assertTrue(guard.is_set())
            with ChecklistStore(self.dest / "scout-todo.sqlite3") as store:
                self.assertEqual(store.load(self.context, halted=False)["evidence_noted"], 1)

    def test_unlinked_old_checklist(self):
        self.edit("scout-leads", "DELETE FROM scout_search_receipts_v1")
        self.edit("scout-leads", "DELETE FROM scout_observations_v1 WHERE rowid=1")
        self.reject()

    def test_missing_lead_store(self):
        (self.data / "scout-leads.sqlite3").unlink()
        self.reject()

    def test_receipt_has_lost_exact_observation(self):
        self.edit("scout-todo", "DELETE FROM scout_checklists_v1")
        self.edit("scout-leads", "DELETE FROM scout_observations_v1 WHERE rowid=1")
        self.reject()

    def test_even_unreferenced_observations_must_be_canonical(self):
        self.edit("scout-leads", "UPDATE scout_observations_v1 SET lead_key=? WHERE rowid=2", ("0"*64,))
        self.reject()

    def test_matching_payload_hash_does_not_allow_invalid_authority(self):
        payload = _json(dict(context=self.context, generation=1, entries={"approved": {}}))
        self.edit("scout-todo", "UPDATE scout_checklists_v1 SET payload=?,digest=?", (payload, _digest(payload)))
        self.reject()

    def test_malformed_profile_payload(self):
        self.edit("owner-profile", "UPDATE owner_profile_v1 SET payload=CAST(x'ff' AS TEXT)")
        self.reject()

    def test_bounded_text_projection(self):
        self.edit("scout-todo", "UPDATE scout_checklists_v1 SET payload=zeroblob(900000)")
        self.reject()

    def test_recomputed_file_and_manifest_hashes_do_not_hide_detached_scope(self):
        manifest = backup.create_backup(self.data, self.copy, confirmed=True)
        self.edit("scout-todo", "UPDATE scout_checklists_v1 SET scope=?", ("0"*64,), root=self.copy)
        row = next(row for row in manifest["files"] if row["name"] == "scout-todo.sqlite3")
        raw = (self.copy / row["name"]).read_bytes()
        row.update(bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
        updated = backup._manifest(manifest["files"], manifest["runtime_state"])
        (self.copy / backup.MANIFEST).write_bytes((_json(updated) + "\n").encode("ascii"))
        with self.assertRaises(ValueError):
            backup.verify_backup(self.copy, expected_manifest_sha256=updated["manifest_sha256"])
        with self.assertRaises(ValueError):
            backup.restore_backup(self.copy, self.dest, confirmed=True)
        self.assertFalse(self.dest.exists())

    def test_check_capacity_before_reading_unbounded_history(self):
        with patch("nexus_exchange.lead_store.MAX_ROWS", 1):
            self.reject()

    def test_legacy_lead_archive_without_receipt_table_is_usable(self):
        with closing(sqlite3.connect(self.data / "scout-leads.sqlite3")) as db:
            db.execute("DROP TABLE scout_search_receipts_v1")
        manifest = backup.create_backup(self.data, self.copy, confirmed=True)
        self.assertEqual(backup.verify_backup(self.copy), manifest)

    def test_empty_checklist_archive_needs_no_observations(self):
        self.edit("scout-todo", "DELETE FROM scout_checklists_v1")
        (self.data / "scout-leads.sqlite3").unlink()
        manifest = backup.create_backup(self.data, self.copy, confirmed=True)
        self.assertEqual(backup.verify_backup(self.copy), manifest)
