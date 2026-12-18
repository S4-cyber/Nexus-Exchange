import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from desktop import run_logged
from nexus_exchange.dashboard_events import project
from nexus_exchange.event_store import EventStore
from nexus_exchange.runtime_guard import RuntimeGuard
from nexus_exchange.governor import Action, decide

NOW=datetime(2026,11,24,12,tzinfo=timezone.utc)

def event(task,state,stamp=NOW):
    return dict(task_id=task,target="synthetic task",state=state,timestamp=stamp.isoformat())

class RuntimeGuardTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory=Path(tmp.name)
        self.now=NOW

    def guard(self):
        return RuntimeGuard(self.directory,clock=lambda:self.now)

    def test_advisory_reservations_deny_halt_during_status(self):
        from threading import Thread
        cases = (
            lambda guard: guard.prepare_advisory_process("unused"),
            lambda guard: guard.start_advisory_process("unused", confirmed=True),
        )
        for invoke in cases:
            with self.subTest(invoke=invoke), self.guard() as guard:
                guard.resume()
                observed = guard.status()
                def halt():
                    try:
                        guard.set()
                    except PermissionError:
                        pass
                def status():
                    worker = Thread(target=halt, daemon=True)
                    worker.start()
                    worker.join(2)
                    self.assertFalse(worker.is_alive(), "signal lock held during status")
                    return observed
                with (patch.object(guard, "status", side_effect=status),
                      patch("nexus_exchange.runtime_guard.ScenarioCouncil") as council,
                      patch("nexus_exchange.runtime_guard.AdvisoryAttemptStore") as ledger,
                      patch("nexus_exchange.runtime_guard.ThreadPoolExecutor") as executor):
                    with self.assertRaises(PermissionError):
                        invoke(guard)
                    council.assert_not_called()
                    ledger.assert_not_called()
                    executor.assert_not_called()
                self.assertTrue(guard.is_set())
                self.assertFalse(guard._advisory_active)
                self.assertIsNone(guard._advisory_preview)
                self.assertFalse(guard.advisory_process_pending())

    def test_advisory_reservations_deny_uncertain_cleanup(self):
        with self.guard() as guard:
            guard.resume()
            for cleanup in (None, True, 0):
                with (self.subTest(cleanup=cleanup),
                      patch.object(guard, "status", return_value=dict(
                          state="offline_ready", advisory_cleanup_unconfirmed=cleanup)),
                      patch("nexus_exchange.runtime_guard.ScenarioCouncil") as council,
                      patch("nexus_exchange.runtime_guard.AdvisoryAttemptStore") as ledger):
                    with self.assertRaises(PermissionError):
                        guard.prepare_advisory_process("unused")
                    with self.assertRaises(PermissionError):
                        guard.start_advisory_process("unused", confirmed=True)
                    council.assert_not_called()
                    ledger.assert_not_called()
                self.assertFalse(guard._advisory_active)
                self.assertIsNone(guard._advisory_preview)
                self.assertFalse(guard.advisory_process_pending())
            with patch.object(guard, "status") as status:
                with self.assertRaises(PermissionError):
                    guard.start_advisory_process("unused", confirmed=False)
                status.assert_not_called()

    def test_advisory_preview_and_start_release_slot_on_inspection_failure(self):
        with self.guard() as guard:
            guard.resume()
            def reject(*args, **kwargs):
                self.assertTrue(guard._advisory_active)
                with self.assertRaises(PermissionError):
                    guard._reserve_local_action(Action.DRAFT)
                raise RuntimeError("synthetic inspection failure")
            with patch("nexus_exchange.runtime_guard.ScenarioCouncil") as council:
                council.return_value.inspect.side_effect = reject
                with self.assertRaisesRegex(RuntimeError, "synthetic inspection failure"):
                    guard.prepare_advisory_process("unused")
                self.assertFalse(guard._advisory_active)
                self.assertIsNone(guard._advisory_preview)
                self.assertFalse(guard.is_set())
                with self.assertRaisesRegex(RuntimeError, "synthetic inspection failure"):
                    guard.start_advisory_process("unused", confirmed=True)
                self.assertFalse(guard._advisory_active)
                self.assertFalse(guard.advisory_process_pending())
                self.assertIsNone(guard._advisory_reservation)
                self.assertTrue(guard.is_set())

    def test_service_reservation_denies_halt_during_status(self):
        from threading import Thread
        cases = (
            ("nexus_exchange.knowledge_broker.run_knowledge_action",
             lambda guard: guard.knowledge_action("list", "unused", role="Council", confirmed=True)),
            ("nexus_exchange.quote_history_store.local_history_action",
             lambda guard: guard.quote_history_action("list", "unused")),
        )
        for target, invoke in cases:
            with self.subTest(target=target), self.guard() as guard:
                guard.resume()
                observed = guard.status()
                def halt():
                    try:
                        guard.set()
                    except PermissionError:
                        pass
                def status():
                    worker = Thread(target=halt, daemon=True)
                    worker.start()
                    worker.join(2)
                    self.assertFalse(worker.is_alive(), "signal lock held during status")
                    return observed
                with patch.object(guard, "status", side_effect=status), patch(target) as adapter:
                    with self.assertRaises(PermissionError):
                        invoke(guard)
                    adapter.assert_not_called()
                self.assertTrue(guard.is_set())
                self.assertFalse(guard._operator_active)

    def test_csv_reservation_denies_uncertain_cleanup_and_unconfirmed_work(self):
        with self.guard() as guard:
            guard.resume()
            for cleanup in (None, True):
                with (self.subTest(cleanup=cleanup),
                      patch.object(guard, "status", return_value=dict(
                          state="offline_ready", advisory_cleanup_unconfirmed=cleanup)),
                      patch.object(guard, "_csv_scoped") as produce):
                    with self.assertRaises(PermissionError):
                        guard.produce_csv_deliverable("unused", raw=b"", specification={}, confirmed=True)
                    produce.assert_not_called()
                    self.assertFalse(guard._operator_active)
            with patch.object(guard, "status") as status:
                with self.assertRaises(PermissionError):
                    guard.produce_csv_deliverable("unused", raw=b"", specification={}, confirmed=False)
                status.assert_not_called()

    def test_csv_reservation_drains_on_success_and_failure(self):
        with self.guard() as guard:
            guard.resume()
            def invoke():
                return guard.produce_csv_deliverable("unused", raw=b"", specification={}, confirmed=True)
            with patch.object(guard, "_csv_scoped") as produce:
                def fail(*args, **kwargs):
                    self.assertTrue(guard._operator_active)
                    raise RuntimeError("synthetic failure")
                produce.side_effect = fail
                with self.assertRaisesRegex(RuntimeError, "synthetic failure"):
                    invoke()
                self.assertFalse(guard._operator_active)
                def success(*args, **kwargs):
                    self.assertTrue(guard._operator_active)
                    return {"external_authority": False}
                produce.side_effect = success
                self.assertEqual(invoke(), {"external_authority": False})
                self.assertFalse(guard._operator_active)

    def test_browser_reservation_denies_halt_during_status(self):
        from threading import Thread
        cases = (
            ("nexus_exchange.browser_fixture_runner._run_fixture", "browser_fixture"),
            ("nexus_exchange.runtime_guard.ThreadPoolExecutor", "start_browser_process"),
        )
        for target, method in cases:
            with self.subTest(method=method), self.guard() as guard:
                guard.resume()
                observed = guard.status()
                def halt():
                    try:
                        guard.set()
                    except PermissionError:
                        pass
                def status():
                    worker = Thread(target=halt, daemon=True)
                    worker.start()
                    worker.join(2)
                    self.assertFalse(worker.is_alive(), "signal lock held during status")
                    return observed
                with patch.object(guard, "status", side_effect=status), patch(target) as launch:
                    with self.assertRaises(PermissionError):
                        getattr(guard, method)("procurement", confirmed=True)
                    launch.assert_not_called()
                self.assertTrue(guard.is_set())
                self.assertFalse(guard._browser_active)
                self.assertFalse(guard.browser_process_pending())

    def test_browser_reservation_denies_uncertain_cleanup(self):
        with self.guard() as guard:
            guard.resume()
            state = dict(state="offline_ready", advisory_cleanup_unconfirmed=None)
            for method in ("browser_fixture", "start_browser_process"):
                with (self.subTest(method=method),
                      patch.object(guard, "status", return_value=state),
                      patch("nexus_exchange.browser_fixture_runner._run_fixture") as runner,
                      patch("nexus_exchange.runtime_guard.ThreadPoolExecutor") as executor):
                    with self.assertRaises(PermissionError):
                        getattr(guard, method)("procurement", confirmed=True)
                    runner.assert_not_called()
                    executor.assert_not_called()
                self.assertFalse(guard._browser_active)
                self.assertFalse(guard.browser_process_pending())

    def test_browser_reservation_marks_active_and_drains(self):
        with self.guard() as guard:
            guard.resume()
            with patch("nexus_exchange.browser_fixture_runner._run_fixture") as runner:
                def run(plan, *, halted, halt_check):
                    self.assertTrue(guard._browser_active)
                    self.assertFalse(halted or halt_check())
                    with self.assertRaises(PermissionError):
                        guard._reserve_local_action(Action.DRAFT)
                    return {"external_authority": False}
                runner.side_effect = run
                self.assertEqual(guard.browser_fixture("procurement", confirmed=True),
                                 {"external_authority": False})
            self.assertFalse(guard._browser_active)
            self.assertFalse(guard.browser_process_pending())

    def test_local_reservation_denies_halt_during_status(self):
        from threading import Thread
        cases = (
            ("nexus_exchange.runtime_guard.ScenarioCouncil",
             lambda guard: guard.council_action("inspect", "unused")),
            ("nexus_exchange.operator_scenarios.OperatorScenario",
             lambda guard: guard.operator_action("history", "unused", draft_id="a"*64)),
            ("nexus_exchange.operator_scenarios.OperatorScenario",
             lambda guard: guard.operator_action("followup_forget", "unused",
                 draft_id="a"*64, recipient_id="b"*64, expected=None, confirmed=True)),
        )
        for target, invoke in cases:
            with self.subTest(target=target), self.guard() as guard:
                guard.resume()
                observed = guard.status()
                def halt():
                    try:
                        guard.set()
                    except PermissionError:
                        pass  # Foreign thread signals cancellation but cannot persist it.
                def status():
                    worker = Thread(target=halt, daemon=True)
                    worker.start()
                    worker.join(2)
                    self.assertFalse(worker.is_alive(), "signal lock held during status")
                    return observed
                with patch.object(guard, "status", side_effect=status), patch(target) as adapter:
                    with self.assertRaises(PermissionError):
                        invoke(guard)
                    adapter.assert_not_called()
                self.assertTrue(guard.is_set())
                self.assertFalse(guard._council_active or guard._operator_active)

    def test_local_reservation_denies_nonready_and_uncertain_status(self):
        with self.guard() as guard:
            guard.resume()
            for state in (dict(state="halted", advisory_cleanup_unconfirmed=False),
                          dict(state="offline_ready", advisory_cleanup_unconfirmed=True),
                          dict(state="offline_ready", advisory_cleanup_unconfirmed=None)):
                with (self.subTest(state=state),
                      patch.object(guard, "status", return_value=state),
                      patch("nexus_exchange.runtime_guard.ScenarioCouncil") as adapter):
                    with self.assertRaises(PermissionError):
                        guard.council_action("inspect", "unused")
                    adapter.assert_not_called()
            for action in (Action.OUTREACH, "evaluate", None):
                with self.assertRaises(PermissionError):
                    guard._reserve_local_action(action)
            self.assertFalse(guard._council_active or guard._operator_active)

    def test_local_reservation_marks_active_and_drains(self):
        with self.guard() as guard:
            guard.resume()
            with patch("nexus_exchange.runtime_guard.ScenarioCouncil") as adapter:
                def inspect(plan_id):
                    self.assertTrue(guard._council_active)
                    self.assertFalse(guard._operator_active)
                    with self.assertRaises(PermissionError):
                        guard.operator_action("history", "unused", draft_id="a"*64)
                    return {"external_authority": False}
                adapter.return_value.inspect.side_effect = inspect
                self.assertEqual(guard.council_action("inspect", "unused"), {"external_authority": False})
            self.assertFalse(guard._council_active)
            with patch("nexus_exchange.operator_scenarios.OperatorScenario") as adapter:
                def history(plan_id, **inputs):
                    self.assertTrue(guard._operator_active)
                    raise ValueError("synthetic rejection")
                adapter.return_value.history.side_effect = history
                with self.assertRaisesRegex(ValueError, "synthetic rejection"):
                    guard.operator_action("history", "unused", draft_id="a"*64)
            self.assertFalse(guard._operator_active)

    def test_corporate_reservations_deny_halt_during_status(self):
        from threading import Thread
        from nexus_exchange.atlas_sec_candidate import CandidatePreview
        key = "a"*64
        preview = CandidatePreview(None, None, "", None, "", (key,))
        cases = (
            ("nexus_exchange.deliverable_files.read_selected_csv",
             lambda g: g.council_corporate_plan_summaries(
                 preview=preview, compiled_path=None, confirmed=True)),
            ("nexus_exchange.council_corporate_context.build_council_corporate_context",
             lambda g: g.council_corporate_context(key, preview=preview,
                 supplier_key=key, compiled_path=None, declaration_path=None, confirmed=True)),
            ("nexus_exchange.operator_scenarios.OperatorScenario",
             lambda g: g.council_corporate_correspondence(key, preview=preview,
                 supplier_key=key, compiled_path=None, declaration_path=None,
                 draft_id=key, recipient_id=key, confirmed=True)),
        )
        for target, invoke in cases:
            with self.subTest(target=target), self.guard() as guard:
                guard.resume()
                for name in ("scout-leads.sqlite3", "archive.sqlite3", "owner-profile.sqlite3"):
                    (self.directory / name).touch(exist_ok=True)
                observed = guard.status()
                def halt():
                    try:
                        guard.set()
                    except PermissionError:
                        pass
                def status():
                    worker = Thread(target=halt, daemon=True)
                    worker.start()
                    worker.join(2)
                    self.assertFalse(worker.is_alive(), "signal lock held during status")
                    return observed
                with (patch("nexus_exchange.atlas_sec_candidate.prepare_candidate_preview",
                            return_value=preview),
                      patch.object(guard, "status", side_effect=status),
                      patch(target) as adapter):
                    with self.assertRaises(PermissionError):
                        invoke(guard)
                    adapter.assert_not_called()
                self.assertTrue(guard.is_set())
                self.assertFalse(guard._council_active or guard._operator_active)

    def test_corporate_reservations_deny_uncertain_cleanup(self):
        from nexus_exchange.atlas_sec_candidate import CandidatePreview
        key = "a"*64
        preview = CandidatePreview(None, None, "", None, "", (key,))
        with self.guard() as guard:
            guard.resume()
            for name in ("scout-leads.sqlite3", "archive.sqlite3", "owner-profile.sqlite3"):
                (self.directory / name).touch(exist_ok=True)
            with (patch("nexus_exchange.atlas_sec_candidate.prepare_candidate_preview",
                        return_value=preview),
                  patch.object(guard, "status", return_value=dict(
                      state="offline_ready", advisory_cleanup_unconfirmed=None)),
                  patch("nexus_exchange.deliverable_files.read_selected_csv") as read,
                  patch("nexus_exchange.council_corporate_context.build_council_corporate_context") as build,
                  patch("nexus_exchange.operator_scenarios.OperatorScenario") as adapter):
                with self.assertRaises(PermissionError):
                    guard.council_corporate_plan_summaries(
                        preview=preview, compiled_path=None, confirmed=True)
                with self.assertRaises(PermissionError):
                    guard.council_corporate_context(key, preview=preview,
                        supplier_key=key, compiled_path=None, declaration_path=None, confirmed=True)
                with self.assertRaises(PermissionError):
                    guard.council_corporate_correspondence(key, preview=preview,
                        supplier_key=key, compiled_path=None, declaration_path=None,
                        draft_id=key, recipient_id=key, confirmed=True)
                read.assert_not_called()
                build.assert_not_called()
                adapter.assert_not_called()
            self.assertFalse(guard._council_active or guard._operator_active)

    def test_corporate_summary_reservation_drains_after_rejection(self):
        from nexus_exchange.atlas_sec_candidate import CandidatePreview
        preview = CandidatePreview(None, None, "", None, "", ())
        with self.guard() as guard:
            guard.resume()
            def reject(*args, **kwargs):
                self.assertTrue(guard._council_active)
                with self.assertRaises(PermissionError):
                    guard._reserve_local_action(Action.DRAFT)
                raise ValueError("synthetic read failure")
            with (patch("nexus_exchange.atlas_sec_candidate.prepare_candidate_preview",
                        return_value=preview),
                  patch("nexus_exchange.deliverable_files.read_selected_csv",
                        side_effect=reject)):
                with self.assertRaisesRegex(ValueError, "synthetic read failure"):
                    guard.council_corporate_plan_summaries(
                        preview=preview, compiled_path=None, confirmed=True)
            self.assertFalse(guard._council_active or guard._operator_active)

    def test_corporate_context_declined_or_halted_before_inspection(self):
        with self.guard() as guard:
            with patch("nexus_exchange.runtime_guard.ScenarioCouncil.inspect_read_only") as inspect:
                for confirmed in (True, False, 1, None):
                    with self.assertRaises(PermissionError):
                        guard.council_corporate_context("unused", preview=None,
                            supplier_key=None, compiled_path=None, declaration_path=None,
                            confirmed=confirmed)
                guard.resume()
                for confirmed in (False, 1, None):
                    with self.assertRaises(PermissionError):
                        guard.council_corporate_context("unused", preview=None,
                            supplier_key=None, compiled_path=None, declaration_path=None,
                            confirmed=confirmed)
                with self.assertRaises(ValueError):
                    guard.council_corporate_context("unused", preview=None,
                        supplier_key=None, compiled_path=None, declaration_path=None,
                        confirmed=True)
                inspect.assert_not_called()
                self.assertFalse(guard._council_active)

    def test_corporate_context_requires_existing_stores(self):
        from nexus_exchange.atlas_sec_candidate import CandidatePreview
        preview = CandidatePreview(None, None, "", None, "", ())
        with self.guard() as guard:
            guard.resume()
            with patch("nexus_exchange.runtime_guard.ScenarioCouncil.inspect_read_only") as inspect:
                with self.assertRaisesRegex(ValueError, "existing local corporate context stores"):
                    guard.council_corporate_context("unused", preview=preview,
                        supplier_key=None, compiled_path=None, declaration_path=None,
                        confirmed=True)
                inspect.assert_not_called()
            self.assertFalse((self.directory / "archive.sqlite3").exists())
            self.assertFalse((self.directory / "scout-leads.sqlite3").exists())
            self.assertFalse(guard._council_active)

    def test_followup_archive_runtime_owner_boundary(self):
        draft_id='a'*64
        recipient_id='b'*64
        inputs=dict(draft_id=draft_id,recipient_id=recipient_id,expected=None,confirmed=True)
        with self.guard() as guard:
            with patch("nexus_exchange.runtime_followup.run_followup_action") as run:
                with self.assertRaises(PermissionError):
                    guard.operator_action("followup_forget","unused",**inputs)
                guard.resume()
                for declined in (False,1,None):
                    with self.assertRaises(PermissionError):
                        guard.operator_action("followup_forget","unused",**dict(inputs,confirmed=declined))
                run.assert_not_called()
                with patch("nexus_exchange.operator_scenarios.OperatorScenario") as adapter:
                    adapter.return_value._thread_scope.return_value=(
                        {"draft_id":draft_id},{"recipient_id":recipient_id})
                    def local(archive, action, draft, recipient, **kw):
                        self.assertTrue(guard._operator_active)
                        self.assertEqual(archive.path,self.directory.resolve()/"diplomat-drafts.dpapi")
                        self.assertEqual((action,draft,recipient),("forget",draft_id,recipient_id))
                        self.assertEqual(kw["scope"](),(draft_id,recipient_id))
                        kw["permit"]()
                        with self.assertRaises(PermissionError):
                            guard.operator_action("followup_forget","unused",**inputs)
                        return {"state":"ABSENT","historical_only":True,
                                "external_authority":False,"send_enabled":False}
                    run.side_effect=local
                    result=guard.operator_action("followup_forget","unused",**inputs)
                    self.assertEqual(result["state"],"ABSENT")
                    self.assertFalse(guard._operator_active)
                    run.side_effect=ValueError("synthetic rejection")
                    with self.assertRaises(ValueError):
                        guard.operator_action("followup_forget","unused",**inputs)
                    self.assertFalse(guard._operator_active)

    def test_new_session_halted_and_resume_is_local_only(self):
        with self.guard() as guard:
            self.assertTrue(guard.is_set())
            self.assertEqual(guard.status()["state"],"halted")
            self.assertEqual(guard.status()["reason"],"startup")
            guard.resume()
            self.assertFalse(guard.is_set())
            self.assertTrue(decide(Action.RESEARCH_LOCAL,halted=guard.is_set()).allowed)
            for action in (Action.OUTREACH,Action.BID,Action.SIGNATURE,Action.PAYMENT):
                self.assertFalse(decide(action,halted=guard.is_set()).allowed)
            self.assertFalse(guard.status()["external_authority"])

    def test_status_marker_failure_latches_halt_without_database_write(self):
        with self.guard() as guard:
            guard.resume()
            guard._advisory_preview=object()
            previous=guard._read()
            db=guard.events.db
            db.execute("CREATE TRIGGER bad_marker AFTER INSERT ON advisory_launch_v1 BEGIN SELECT 1; END")
            changes=db.total_changes
            with self.assertRaisesRegex(ValueError,"trigger"):
                guard.status()
            self.assertTrue(guard.is_set())
            self.assertTrue(guard._faulted)
            self.assertIsNone(guard._advisory_preview)
            self.assertFalse(db.in_transaction)
            self.assertEqual(db.total_changes,changes)
            self.assertEqual(guard._read(),previous)
            db.execute("DROP TRIGGER bad_marker")
            self.assertEqual(guard.status()["reason"],"persistence_fault")
            self.assertEqual(guard.status()["state"],"halted")
            with self.assertRaises(PermissionError):
                guard.resume()

    def test_status_missing_runtime_row_latches_halt_without_write(self):
        with self.guard() as guard:
            guard.resume()
            guard._advisory_preview=object()
            db=guard.events.db
            previous=guard._read()
            db.execute("DELETE FROM runtime_guard_v1")
            changes=db.total_changes
            try:
                with self.assertRaisesRegex(ValueError,"runtime state missing"):
                    guard.status()
                self.assertTrue(guard.is_set())
                self.assertTrue(guard._faulted)
                self.assertIsNone(guard._advisory_preview)
                self.assertEqual(db.total_changes,changes)
            finally:
                db.execute("INSERT INTO runtime_guard_v1 VALUES (1,?,?,?,?)",
                    (previous["state"],previous["reason"],previous["revision"],previous["changed_at"]))
            self.assertEqual(guard.status()["reason"],"persistence_fault")
            with self.assertRaises(PermissionError):
                guard.resume()

    def test_status_malformed_runtime_row_latches_halt_without_write(self):
        with self.guard() as guard:
            guard.resume()
            guard._advisory_preview=object()
            db=guard.events.db
            previous=guard._read()
            db.execute("UPDATE runtime_guard_v1 SET state='bad'")
            changes=db.total_changes
            try:
                with self.assertRaisesRegex(ValueError,"invalid persisted runtime state"):
                    guard.status()
                self.assertTrue(guard.is_set())
                self.assertTrue(guard._faulted)
                self.assertIsNone(guard._advisory_preview)
                self.assertEqual(db.total_changes,changes)
            finally:
                db.execute("UPDATE runtime_guard_v1 SET state=?",(previous["state"],))
            self.assertEqual(guard.status()["state"],"halted")
            with self.assertRaises(PermissionError):
                guard.resume()

    def test_status_unreadable_runtime_state_latches_halt(self):
        with self.guard() as guard:
            guard.resume()
            guard._advisory_preview=object()
            previous=guard._read()
            with patch.object(guard,"_read",side_effect=OSError("synthetic read failure")):
                with self.assertRaisesRegex(OSError,"synthetic read failure"):
                    guard.status()
            self.assertTrue(guard.is_set())
            self.assertTrue(guard._faulted)
            self.assertIsNone(guard._advisory_preview)
            self.assertEqual(guard._read(),previous)
            with self.assertRaises(PermissionError):
                guard.resume()

    def test_temp_shadow_never_receives_runtime_mutations(self):
        with self.guard() as guard:
            db=guard.events.db
            previous=guard._read()
            db.execute("CREATE TEMP TABLE runtime_guard_v1 AS SELECT * FROM main.runtime_guard_v1")
            db.execute("CREATE UNIQUE INDEX temp.shadow_slot ON runtime_guard_v1(slot)")
            shadow=db.execute("SELECT * FROM temp.runtime_guard_v1").fetchall()
            guard.resume()
            self.assertEqual(db.execute("SELECT state,reason,revision FROM main.runtime_guard_v1").fetchone(),
                ("offline_ready","explicit_resume",previous["revision"]+1))
            guard.set()
            self.assertEqual(db.execute("SELECT state,reason,revision FROM main.runtime_guard_v1").fetchone(),
                ("halted","emergency",previous["revision"]+2))
            self.assertEqual(db.execute("SELECT * FROM temp.runtime_guard_v1").fetchall(),shadow)

    def test_status_durable_halt_cannot_be_hidden_by_temp_shadow(self):
        with self.guard() as guard:
            guard.resume()
            guard._advisory_preview=object()
            db=guard.events.db
            db.execute("CREATE TEMP TABLE runtime_guard_v1 AS SELECT * FROM main.runtime_guard_v1")
            db.execute("UPDATE main.runtime_guard_v1 SET state='halted',reason='emergency'")
            changes=db.total_changes
            with self.assertRaisesRegex(ValueError,"runtime state disagrees"):
                guard.status()
            self.assertTrue(guard.is_set())
            self.assertTrue(guard._faulted)
            self.assertIsNone(guard._advisory_preview)
            self.assertEqual(db.total_changes,changes)
            with self.assertRaises(PermissionError):
                guard.resume()

    def test_already_resumed_runtime_revalidates_primary_state(self):
        with self.guard() as guard:
            guard.resume()
            guard._advisory_preview=object()
            db=guard.events.db
            db.execute("UPDATE main.runtime_guard_v1 SET state='halted',reason='emergency'")
            changes=db.total_changes
            with self.assertRaisesRegex(ValueError,"runtime state disagrees"):
                guard.resume()
            self.assertTrue(guard.is_set())
            self.assertTrue(guard._faulted)
            self.assertIsNone(guard._advisory_preview)
            self.assertEqual(db.total_changes,changes)
            with self.assertRaises(PermissionError):
                guard.resume()

    def test_repeated_resume_does_not_mutate_healthy_state(self):
        with self.guard() as guard:
            guard.resume()
            before=guard._read()
            changes=guard.events.db.total_changes
            guard.resume()
            self.assertFalse(guard.is_set())
            self.assertEqual(guard._read(),before)
            self.assertEqual(guard.events.db.total_changes,changes)

    def test_prepare_marker_failure_halts_before_council_inspection(self):
        with self.guard() as guard:
            guard.resume()
            db=guard.events.db
            db.execute("CREATE TRIGGER bad_marker AFTER INSERT ON advisory_launch_v1 BEGIN SELECT 1; END")
            with patch("nexus_exchange.runtime_guard.ScenarioCouncil.inspect") as inspect:
                with self.assertRaisesRegex(ValueError,"trigger"):
                    guard.prepare_advisory_process("synthetic-plan")
                inspect.assert_not_called()
            self.assertTrue(guard.is_set())
            self.assertTrue(guard._faulted)
            self.assertIsNone(guard._advisory_preview)
            self.assertFalse(db.in_transaction)
            db.execute("DROP TRIGGER bad_marker")
            with self.assertRaises(PermissionError):
                guard.resume()

    def test_resume_unsafe_marker_durability_requires_restart(self):
        with self.guard() as guard:
            db=guard.events.db
            previous=guard._read()
            db.execute("PRAGMA synchronous=OFF")
            try:
                with self.assertRaisesRegex(PermissionError,"durability"):
                    guard.resume()
                self.assertTrue(guard.is_set())
                self.assertTrue(guard._faulted)
                self.assertEqual(guard._read(),previous)
                self.assertFalse(db.in_transaction)
            finally:
                db.execute("PRAGMA synchronous=FULL")
            with self.assertRaises(PermissionError):
                guard.resume()
        with self.guard() as guard:
            self.assertTrue(guard.is_set())
            guard.resume()
            self.assertFalse(guard.is_set())

    def test_resume_rejects_live_marker_schema_drift(self):
        with self.guard() as guard:
            guard.events.db.execute("DROP TABLE advisory_launch_v1")
            guard.events.db.execute("CREATE VIEW advisory_launch_v1 AS SELECT 1 AS slot, NULL AS reservation_id WHERE 0")
            with self.assertRaisesRegex(ValueError, "schema"):
                guard.resume()
            self.assertTrue(guard.is_set())
            self.assertFalse(guard.events.db.in_transaction)

    def test_recovery_rejects_live_marker_trigger(self):
        with self.guard() as guard:
            guard.events.db.execute("CREATE TRIGGER bad_marker AFTER INSERT ON advisory_launch_v1 BEGIN SELECT 1; END")
            with self.assertRaisesRegex(ValueError, "trigger"):
                guard.recover_advisory()
            self.assertTrue(guard.is_set())
            self.assertFalse(guard.events.db.in_transaction)

    def test_halt_persists_and_reopen_requires_explicit_resume(self):
        with self.guard() as guard:
            guard.resume()
            guard.set()
            self.assertTrue(guard.is_set())
            self.assertEqual(guard.status()["reason"],"emergency")
        with self.guard() as guard:
            self.assertTrue(guard.is_set())
            guard.resume()
            self.assertFalse(guard.is_set())

    def test_exclusive_process_lock(self):
        script=("from nexus_exchange.runtime_guard import RuntimeGuard; import sys; "
                "g=RuntimeGuard(sys.argv[1]); g.close()")
        with self.guard():
            result=subprocess.run([sys.executable,"-c",script,str(self.directory)],
                                  capture_output=True,timeout=15)
            self.assertNotEqual(result.returncode,0)
        result=subprocess.run([sys.executable,"-c",script,str(self.directory)],
                              capture_output=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stderr.decode(errors="replace"))

    def test_crash_recovery_no_replay(self):
        script=("from nexus_exchange.runtime_guard import RuntimeGuard; import sys,os; "
                "from datetime import datetime,timezone; "
                "n=datetime(2026,11,24,12,tzinfo=timezone.utc); "
                "g=RuntimeGuard(sys.argv[1],clock=lambda:n); g.resume(); "
                "g.events.append(dict(task_id='crashed',target='synthetic task',state='queued',timestamp=n.isoformat())); "
                "g.events.append(dict(task_id='crashed',target='synthetic task',state='running',timestamp=n.isoformat())); "
                "os._exit(0)")
        result=subprocess.run([sys.executable,"-c",script,str(self.directory)],
                              capture_output=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stderr.decode(errors="replace"))
        self.now+=timedelta(seconds=1)
        with self.guard() as guard:
            self.assertTrue(guard.is_set())
            self.assertEqual(guard.recovered_count,1)
            view=project(guard.events.read())
            self.assertEqual(view["history"][-1].state,"interrupted")
            self.assertEqual(view["successful_tasks"],0)
            self.assertEqual(view["tasks"],())
            guard.resume()
            self.assertFalse(guard.is_set())
        with self.guard() as guard:
            self.assertEqual(guard.recovered_count,0)
            self.assertEqual(len(guard.events.read()),3)

    def test_recovery_handles_all_active_tasks_not_just_first_page(self):
        store=EventStore(self.directory/"events.sqlite3")
        try:
            for i in range(14):
                store.append(event(str(i),"queued"))
                if i%2:
                    store.append(event(str(i),"running"))
            store.append(event("done","queued"))
            store.append(event("done","running"))
            store.append(event("done","succeeded"))
        finally:
            store.close()
        with self.guard() as guard:
            self.assertEqual(guard.recovered_count,14)
            view=project(guard.events.read())
            self.assertEqual(view["tasks"],())
            self.assertEqual(view["successful_tasks"],1)
            self.assertEqual(sum(e.state=="interrupted" for e in view["history"]),14)

    def test_resume_refused_when_tasks_active(self):
        with self.guard() as guard:
            guard.events.append(event("a","queued"))
            with self.assertRaises(PermissionError):
                guard.resume()
            self.assertTrue(guard.is_set())
            guard.events.append(event("a","cancelled"))
            guard.resume()
            self.assertFalse(guard.is_set())

    def test_failed_persistence_never_clears_stop(self):
        with self.guard() as guard:
            guard.resume()
            with patch.object(guard,"_persist",side_effect=OSError("synthetic")):
                with self.assertRaises(OSError):
                    guard.set()
            self.assertTrue(guard.is_set())
            with self.assertRaises(PermissionError):
                guard.resume()

    def test_corrupt_state_fails_closed_and_releases_lock(self):
        with self.guard():
            pass
        store=EventStore(self.directory/"events.sqlite3")
        try:
            store.db.execute("UPDATE runtime_guard_v1 SET state='unsafe'")
        finally:
            store.close()
        with self.assertRaises(ValueError):
            self.guard()
        store=EventStore(self.directory/"events.sqlite3")
        try:
            store.db.execute("DELETE FROM runtime_guard_v1")
        finally:
            store.close()
        with self.guard() as guard:
            self.assertTrue(guard.is_set())

    def test_backward_clock_recovery_fails_without_mutating_history(self):
        store=EventStore(self.directory/"events.sqlite3")
        try:
            store.append(event("future","queued",NOW+timedelta(days=1)))
        finally:
            store.close()
        with self.assertRaises(ValueError):
            self.guard()
        store=EventStore(self.directory/"events.sqlite3")
        try:
            self.assertEqual(len(store.read()),1)
        finally:
            store.close()
        self.now+=timedelta(days=1)
        with self.guard() as guard:
            self.assertEqual(guard.recovered_count,1)

    def test_halted_worker_does_not_dispatch(self):
        with self.guard() as guard:
            with patch("desktop.demo") as work:
                self.assertEqual(run_logged(guard.events,guard),())
                work.assert_not_called()
            self.assertEqual([e["state"] for e in guard.events.read()],["queued","cancelled"])

    def test_recovery_transaction_rolls_back_on_insert_failure(self):
        import sqlite3
        store=EventStore(self.directory/"events.sqlite3")
        try:
            store.append(event("a","queued"))
            store.append(event("b","queued"))
            store.db.execute("""CREATE TRIGGER fail_recovery BEFORE INSERT ON events
                WHEN json_extract(NEW.payload,'$.state')='interrupted'
                AND json_extract(NEW.payload,'$.task_id')='b'
                BEGIN SELECT RAISE(ABORT,'synthetic'); END""")
            with self.assertRaises(sqlite3.IntegrityError):
                store.recover_interrupted(now=NOW)
            self.assertEqual(len(store.read()),2)
            self.assertFalse(store.db.in_transaction)
            store.db.execute("DROP TRIGGER fail_recovery")
            self.assertEqual(store.recover_interrupted(now=NOW),2)
            self.assertEqual(store.recover_interrupted(now=NOW),0)
        finally:
            store.close()

    def test_ignored_startup_does_not_report_initialized_runtime(self):
        with self.guard():
            pass
        store=EventStore(self.directory/"events.sqlite3")
        try:
            store.db.execute("DELETE FROM runtime_guard_v1")
            store.db.execute("""CREATE TRIGGER ignore_startup BEFORE INSERT ON runtime_guard_v1
                BEGIN SELECT RAISE(IGNORE); END""")
        finally:
            store.close()
        with self.assertRaisesRegex(ValueError,"runtime state not persisted"):
            self.guard()
        store=EventStore(self.directory/"events.sqlite3")
        try:
            self.assertEqual(store.db.execute("SELECT COUNT(*) FROM runtime_guard_v1").fetchone(),(0,))
            store.db.execute("DROP TRIGGER ignore_startup")
        finally:
            store.close()
        with self.guard() as guard:
            self.assertTrue(guard.is_set())

    def test_ignored_resume_preserves_halt_and_revision(self):
        with self.guard() as guard:
            previous=guard._read()
            guard.events.db.execute("""CREATE TRIGGER ignore_resume BEFORE UPDATE ON runtime_guard_v1
                WHEN NEW.state='offline_ready' BEGIN SELECT RAISE(IGNORE); END""")
            with self.assertRaisesRegex(ValueError,"runtime state not persisted"):
                guard.resume()
            self.assertTrue(guard.is_set())
            self.assertEqual(guard._read(),previous)
            self.assertFalse(guard.events.db.in_transaction)
            self.assertEqual(guard.status()["reason"],"persistence_fault")
            with self.assertRaises(PermissionError):
                guard.resume()

    def test_rewritten_resume_rolls_back_and_preserves_halt(self):
        with self.guard() as guard:
            previous=guard._read()
            guard.events.db.execute("""CREATE TRIGGER rewrite_resume AFTER UPDATE ON runtime_guard_v1
                WHEN NEW.state='offline_ready'
                BEGIN UPDATE runtime_guard_v1 SET revision=NEW.revision+1; END""")
            with self.assertRaisesRegex(ValueError,"runtime state not persisted"):
                guard.resume()
            self.assertTrue(guard.is_set())
            self.assertEqual(guard._read(),previous)
            self.assertFalse(guard.events.db.in_transaction)

    def test_corrupt_runtime_fields_rejected_before_text_materialization(self):
        with self.guard() as guard:
            db=guard.events.db
            seen=[]
            original_factory=db.text_factory
            def decode(raw):
                seen.append(len(raw))
                return raw.decode("utf-8")
            db.text_factory=decode
            try:
                for column,value in (("state","x"*10000),("reason","startup\x00"+"x"*10000),
                                     ("changed_at",b"x"*32),("reason","é"*7)):
                    with self.subTest(column=column):
                        previous=guard._read()
                        db.execute("UPDATE runtime_guard_v1 SET "+column+"=?",(value,))
                        seen.clear()
                        try:
                            with self.assertRaisesRegex(ValueError,"invalid persisted runtime state"):
                                guard._read()
                            self.assertEqual(seen,[])
                        finally:
                            db.execute("UPDATE runtime_guard_v1 SET "+column+"=?",(previous[column],))
                db.execute("UPDATE runtime_guard_v1 SET reason=CAST(? AS TEXT)",(b"\xff"*7,))
                try:
                    with self.assertRaisesRegex(ValueError,"invalid persisted runtime state"):
                        guard._read()
                finally:
                    db.execute("UPDATE runtime_guard_v1 SET reason='startup'")
            finally:
                db.text_factory=original_factory
