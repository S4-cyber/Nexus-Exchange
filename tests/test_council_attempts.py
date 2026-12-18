import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from nexus_exchange.agent_handoff import parse_handoff
from nexus_exchange.council_attempts import CouncilAttemptStore

NOW=datetime(2026,11,24,12,tzinfo=timezone.utc)
REPORT="a"*64

def handoff(attempt=1,**changes):
    raw=dict(task_id="TASK.1",from_role="Scout",to_role="Council",
        objective="Review synthetic commercial evidence",
        acceptance_criteria=["identity","source"],source_references=["synthetic source"],
        constraints=["offline only"],attempt=attempt)
    raw.update(changes)
    return parse_handoff(raw)

class CouncilAttemptTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"council.sqlite3"
        self.now=NOW

    def register(self,store,h=None,**kw):
        opts=dict(now=self.now,halted=False)
        opts.update(kw)
        return store.register(handoff() if h is None else h,**opts)

    def reserve(self,store,n=1,h=None,**kw):
        opts=dict(now=self.now,halted=False)
        opts.update(kw)
        return store.reserve(handoff(n) if h is None else h,**opts)

    def finish(self,store,ticket,status="RETRY",digest=REPORT,**kw):
        opts=dict(now=self.now,halted=False)
        opts.update(kw)
        return store.complete(ticket,status,digest,**opts)

    def recover(self,store,**kw):
        opts=dict(now=self.now,halted=False,exclusive_owner=True)
        opts.update(kw)
        return store.recover_interrupted("TASK.1",**opts)

    def test_registration_requires_first_attempt_and_trusted_identity(self):
        with CouncilAttemptStore(self.path) as store:
            with self.assertRaises(ValueError):
                self.register(store,handoff(2))
            with self.assertRaises(ValueError):
                self.reserve(store)
            state=self.register(store)
            self.assertEqual(state["next_attempt"],1)
            self.assertEqual(state["state"],"READY")
            self.assertEqual(self.register(store),state)
            with self.assertRaises(ValueError):
                self.register(store,handoff(objective="changed"))
            self.assertFalse(state["external_authority"])

    def test_third_failure_escalates_and_restart_cannot_reset(self):
        with CouncilAttemptStore(self.path) as store:
            self.register(store)
            for n in range(1,4):
                ticket=self.reserve(store,n)
                state=self.finish(store,ticket,"NEEDS_EVIDENCE")
                self.assertEqual(state["attempts_used"],n)
                self.assertEqual(state["state"],"ESCALATE" if n==3 else "NEEDS_EVIDENCE")
        with CouncilAttemptStore(self.path) as store:
            state=store.status("TASK.1",halted=False)
            self.assertEqual(state["state"],"ESCALATE")
            self.assertIsNone(state["next_attempt"])
            self.assertEqual(self.register(store)["attempts_used"],3)
            with self.assertRaises(PermissionError):
                self.reserve(store,1)
            self.assertFalse(state["execution_eligible"])

    def test_reserved_attempt_cannot_dispatch_twice(self):
        with CouncilAttemptStore(self.path) as first,CouncilAttemptStore(self.path) as second:
            self.register(first)
            ticket=self.reserve(first)
            self.assertEqual(ticket["attempt"],1)
            for n in (1,2):
                with self.assertRaises(PermissionError):
                    self.reserve(second,n)
            state=self.finish(second,ticket)
            self.assertEqual(state["next_attempt"],2)
            with self.assertRaises(PermissionError):
                self.reserve(first,1)

    def test_out_of_order_and_changed_handoff_rejected(self):
        with CouncilAttemptStore(self.path) as store:
            self.register(store)
            with self.assertRaises(PermissionError):
                self.reserve(store,2)
            with self.assertRaises(ValueError):
                self.reserve(store,h=handoff(objective="other"))
            self.assertEqual(store.status("TASK.1",halted=False)["attempts_used"],0)

    def test_success_is_review_only_and_terminal(self):
        with CouncilAttemptStore(self.path) as store:
            self.register(store)
            ticket=self.reserve(store)
            result=self.finish(store,ticket,"ADVANCE_REVIEW_ONLY")
            self.assertEqual(result["state"],"ADVANCE_REVIEW_ONLY")
            for flag in ("external_authority","execution_eligible","commercial_facts_verified","release_eligible"):
                self.assertIs(result[flag],False)
            with self.assertRaises(PermissionError):
                self.reserve(store,2)

    def test_completion_replay_is_idempotent_and_conflicts_rejected(self):
        with CouncilAttemptStore(self.path) as store:
            self.register(store)
            ticket=self.reserve(store)
            result=self.finish(store,ticket)
            self.now+=timedelta(seconds=1)
            self.assertEqual(self.finish(store,ticket),result)
            with self.assertRaises(ValueError):
                self.finish(store,ticket,"ADVANCE_REVIEW_ONLY")
            with self.assertRaises(ValueError):
                self.finish(store,dict(ticket,reservation_id="b"*64))

    def test_crash_consumes_attempt_and_never_replays(self):
        with CouncilAttemptStore(self.path) as store:
            self.register(store)
            first=self.reserve(store)
        with CouncilAttemptStore(self.path) as store:
            self.assertEqual(store.status("TASK.1",halted=False)["state"],"RESERVED")
            with self.assertRaises(PermissionError):
                self.reserve(store,1)
            with self.assertRaises(PermissionError):
                self.recover(store,exclusive_owner=False)
            state=self.recover(store)
            self.assertEqual(state["state"],"INTERRUPTED")
            self.assertEqual(state["next_attempt"],2)
            self.assertEqual(self.recover(store),state)
            with self.assertRaises(ValueError):
                self.finish(store,first)
            self.reserve(store,2)
            self.recover(store)
            self.reserve(store,3)
            state=self.recover(store)
            self.assertEqual(state["state"],"ESCALATE")
            self.assertIsNone(state["next_attempt"])

    def test_halt_and_unknown_state_block_every_operation(self):
        with CouncilAttemptStore(self.path) as store:
            self.register(store)
            ticket=self.reserve(store)
            for halted in (True,None,0):
                for action in (lambda:self.register(store,halted=halted),
                               lambda:self.reserve(store,halted=halted),
                               lambda:self.finish(store,ticket,halted=halted),
                               lambda:self.recover(store,halted=halted),
                               lambda:store.status("TASK.1",halted=halted)):
                    with self.assertRaises(PermissionError):
                        action()
            self.assertEqual(store.status("TASK.1",halted=False)["state"],"RESERVED")

    def test_bad_completion_fields_never_change_state(self):
        with CouncilAttemptStore(self.path) as store:
            self.register(store)
            ticket=self.reserve(store)
            for status,digest in (("PASS",REPORT),("RETRY","é"*64),("RETRY",None),(True,REPORT)):
                with self.assertRaises(ValueError):
                    self.finish(store,ticket,status,digest)
            self.assertEqual(store.status("TASK.1",halted=False)["state"],"RESERVED")

    def test_backward_clock_and_transaction_rollback(self):
        with CouncilAttemptStore(self.path) as store:
            self.register(store)
            self.now-=timedelta(seconds=1)
            with self.assertRaises(ValueError):
                self.reserve(store)
            self.now=NOW
            store.db.execute("""CREATE TRIGGER synthetic_failure BEFORE UPDATE ON council_attempts_v1
                BEGIN SELECT RAISE(ABORT,'synthetic'); END""")
            with self.assertRaises(sqlite3.IntegrityError):
                self.reserve(store)
            self.assertFalse(store.db.in_transaction)
            self.assertEqual(store.status("TASK.1",halted=False)["attempts_used"],0)
            store.db.execute("DROP TRIGGER synthetic_failure")
            self.reserve(store)

    def test_corruption_and_bounded_capacity(self):
        with CouncilAttemptStore(self.path) as store:
            self.register(store)
            with patch("nexus_exchange.council_attempts.MAX_TASKS",1):
                self.register(store)
                with self.assertRaisesRegex(ValueError,"capacity"):
                    self.register(store,handoff(task_id="TASK.2"))
            store.db.execute("UPDATE council_attempts_v1 SET payload='{}'")
            with self.assertRaises(ValueError):
                store.status("TASK.1",halted=False)
            with self.assertRaises(ValueError):
                self.reserve(store)

    def test_no_raw_agent_text_or_artifacts_persisted(self):
        with CouncilAttemptStore(self.path) as store:
            self.register(store)
            ticket=self.reserve(store)
            self.finish(store,ticket)
            payload=store.db.execute("SELECT payload FROM council_attempts_v1").fetchone()[0]
            for secret in ("Review synthetic commercial evidence","synthetic source","offline only"):
                self.assertNotIn(secret,payload)
            self.assertIn(REPORT,payload)

    def test_concurrent_reservation_has_exactly_one_winner(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        with CouncilAttemptStore(self.path) as store:
            self.register(store)
        barrier=Barrier(2)
        def contender():
            with CouncilAttemptStore(self.path) as store:
                barrier.wait(timeout=10)
                try:
                    return self.reserve(store)
                except PermissionError:
                    return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            one=pool.submit(contender)
            two=pool.submit(contender)
            results=(one.result(timeout=15),two.result(timeout=15))
        self.assertEqual(sum(result is not None for result in results),1)
        with CouncilAttemptStore(self.path) as store:
            self.assertEqual(store.status("TASK.1",halted=False)["attempts_used"],1)

    def test_recomputed_payload_cannot_change_reservation_identity(self):
        import hashlib
        with CouncilAttemptStore(self.path) as store:
            self.register(store)
            self.reserve(store)
            raw=json.loads(store.db.execute("SELECT payload FROM council_attempts_v1").fetchone()[0])
            raw["attempts"][0]["reservation_id"]="b"*64
            encoded=json.dumps(raw,sort_keys=True,separators=(",",":"),ensure_ascii=True)
            store.db.execute("UPDATE council_attempts_v1 SET payload=?,digest=?",
                (encoded,hashlib.sha256(encoded.encode("ascii")).hexdigest()))
            with self.assertRaises(ValueError):
                store.status("TASK.1",halted=False)

    def test_failed_completion_preserves_reserved_attempt(self):
        with CouncilAttemptStore(self.path) as store:
            self.register(store)
            ticket=self.reserve(store)
            store.db.execute("""CREATE TRIGGER reject_completion BEFORE UPDATE ON council_attempts_v1
                BEGIN SELECT RAISE(ABORT,'synthetic failure'); END""")
            with self.assertRaises(sqlite3.IntegrityError):
                self.finish(store,ticket)
            self.assertFalse(store.db.in_transaction)
            self.assertEqual(store.status("TASK.1",halted=False)["state"],"RESERVED")
            store.db.execute("DROP TRIGGER reject_completion")
            self.assertEqual(self.finish(store,ticket)["next_attempt"],2)

    def test_ignored_registration_never_reports_ready(self):
        with CouncilAttemptStore(self.path) as store:
            store.db.execute("""CREATE TRIGGER ignore_registration BEFORE INSERT ON council_attempts_v1
                BEGIN SELECT RAISE(IGNORE); END""")
            with self.assertRaises(ValueError):
                self.register(store)
            self.assertFalse(store.db.in_transaction)
            self.assertEqual(store.db.execute("SELECT COUNT(*) FROM council_attempts_v1").fetchone(),(0,))
            store.db.execute("DROP TRIGGER ignore_registration")
            self.assertEqual(self.register(store)["state"],"READY")

    def test_ignored_reservation_and_completion_do_not_report_success(self):
        with CouncilAttemptStore(self.path) as store:
            self.register(store)
            store.db.execute("""CREATE TRIGGER ignore_update BEFORE UPDATE ON council_attempts_v1
                BEGIN SELECT RAISE(IGNORE); END""")
            with self.assertRaises(ValueError):
                self.reserve(store)
            self.assertFalse(store.db.in_transaction)
            self.assertEqual(store.status("TASK.1",halted=False)["state"],"READY")
            store.db.execute("DROP TRIGGER ignore_update")
            ticket=self.reserve(store)
            store.db.execute("""CREATE TRIGGER ignore_update BEFORE UPDATE ON council_attempts_v1
                BEGIN SELECT RAISE(IGNORE); END""")
            with self.assertRaises(ValueError):
                self.finish(store,ticket,"ADVANCE_REVIEW_ONLY")
            self.assertFalse(store.db.in_transaction)
            self.assertEqual(store.status("TASK.1",halted=False)["state"],"RESERVED")
            store.db.execute("DROP TRIGGER ignore_update")
            self.assertEqual(self.finish(store,ticket)["next_attempt"],2)

    def test_after_trigger_mutation_rolls_back_reservation(self):
        with CouncilAttemptStore(self.path) as store:
            self.register(store)
            store.db.execute("""CREATE TRIGGER rewrite_update AFTER UPDATE ON council_attempts_v1
                BEGIN UPDATE council_attempts_v1 SET payload='{}' WHERE task_id=NEW.task_id; END""")
            with self.assertRaises(ValueError):
                self.reserve(store)
            self.assertFalse(store.db.in_transaction)
            self.assertEqual(store.status("TASK.1",halted=False)["state"],"READY")

    def test_failed_multi_task_recovery_rolls_back_all_changes(self):
        with CouncilAttemptStore(self.path) as store:
            for task_id in ("TASK.1","TASK.2"):
                self.register(store,handoff(task_id=task_id))
                self.reserve(store,h=handoff(task_id=task_id))
            store.db.execute("""CREATE TRIGGER ignore_second BEFORE UPDATE ON council_attempts_v1
                WHEN OLD.task_id='TASK.2' BEGIN SELECT RAISE(IGNORE); END""")
            with self.assertRaises(ValueError):
                store._runtime_recover_all(now=self.now)
            self.assertFalse(store.db.in_transaction)
            for task_id in ("TASK.1","TASK.2"):
                self.assertEqual(store.status(task_id,halted=False)["state"],"RESERVED")
            store.db.execute("DROP TRIGGER ignore_second")
            self.assertEqual(store._runtime_recover_all(now=self.now),dict(recovered=2,escalated=0))

    def test_temp_task_shadow_cannot_reset_terminal_history(self):
        with CouncilAttemptStore(self.path) as store:
            self.register(store)
            self.finish(store,self.reserve(store),"ADVANCE_REVIEW_ONLY")
            store.db.execute("""CREATE TEMP TABLE COUNCIL_ATTEMPTS_V1 AS
                SELECT * FROM main.council_attempts_v1 WHERE 0""")
            for operation in (lambda:self.register(store),lambda:self.reserve(store),
                    lambda:store.status("TASK.1",halted=False),
                    lambda:store._runtime_pending(now=self.now),
                    lambda:store._runtime_recover_all(now=self.now)):
                with self.assertRaisesRegex(ValueError,"shadow"):
                    operation()
                self.assertFalse(store.db.in_transaction)
            store.db.execute("DROP TABLE temp.COUNCIL_ATTEMPTS_V1")
            self.assertEqual(store.status("TASK.1",halted=False)["state"],"ADVANCE_REVIEW_ONLY")
            with self.assertRaises(PermissionError):
                self.reserve(store)

    def test_temp_audit_view_blocks_reads_and_writes(self):
        with CouncilAttemptStore(self.path) as store:
            self.register(store)
            ticket=self.reserve(store)
            store.db.execute("""CREATE TEMP VIEW council_review_audit_v1 AS
                SELECT * FROM main.council_review_audit_v1 WHERE 0""")
            for operation in (lambda:store.audit_history("TASK.1",halted=False),
                              lambda:self.finish(store,ticket)):
                with self.assertRaisesRegex(ValueError,"shadow"):
                    operation()
                self.assertFalse(store.db.in_transaction)
            store.db.execute("DROP VIEW temp.council_review_audit_v1")
            self.assertEqual(store.status("TASK.1",halted=False)["state"],"RESERVED")
            self.assertEqual(self.finish(store,ticket)["next_attempt"],2)

    def test_unrelated_temp_relation_does_not_block_council(self):
        with CouncilAttemptStore(self.path) as store:
            store.db.execute("CREATE TEMP TABLE unrelated_fixture(value TEXT)")
            self.register(store)
            self.assertEqual(self.finish(store,self.reserve(store))["next_attempt"],2)

    def test_disk_ledger_refuses_unsafe_journal_modes(self):
        with CouncilAttemptStore(self.path) as store:
            self.register(store)
            for mode in ("OFF","MEMORY"):
                with self.subTest(mode=mode):
                    self.assertEqual(store.db.execute("PRAGMA main.journal_mode="+mode).fetchone()[0],
                                     mode.lower())
                    with self.assertRaisesRegex(ValueError,"durability"):
                        self.reserve(store)
                    self.assertFalse(store.db.in_transaction)
                    self.assertEqual(store.db.execute("PRAGMA main.journal_mode").fetchone()[0],
                                     mode.lower())
            store.db.execute("PRAGMA main.journal_mode=DELETE")
            self.assertEqual(store.status("TASK.1",halted=False)["state"],"READY")
            self.assertEqual(self.reserve(store)["attempt"],1)

    def test_disk_ledger_requires_full_synchronization(self):
        with CouncilAttemptStore(self.path) as store:
            self.register(store)
            ticket=self.reserve(store)
            for mode,expected in (("OFF",0),("NORMAL",1)):
                with self.subTest(mode=mode):
                    store.db.execute("PRAGMA main.synchronous="+mode)
                    for operation in (lambda:store.status("TASK.1",halted=False),
                                      lambda:self.finish(store,ticket),
                                      lambda:store._runtime_recover_all(now=self.now)):
                        with self.assertRaisesRegex(ValueError,"durability"):
                            operation()
                        self.assertFalse(store.db.in_transaction)
                    self.assertEqual(store.db.execute("PRAGMA main.synchronous").fetchone()[0],expected)
            store.db.execute("PRAGMA main.synchronous=FULL")
            self.assertEqual(store.status("TASK.1",halted=False)["state"],"RESERVED")
            self.assertEqual(self.finish(store,ticket)["next_attempt"],2)

    def test_durable_journal_modes_and_memory_fixture(self):
        with CouncilAttemptStore(self.path) as store:
            for n,mode in enumerate(("DELETE","TRUNCATE","PERSIST","WAL"),1):
                self.assertEqual(store.db.execute("PRAGMA main.journal_mode="+mode).fetchone()[0],
                                 mode.lower())
                h=handoff(task_id="MODE."+str(n))
                self.register(store,h)
                self.assertEqual(self.finish(store,self.reserve(store,h=h))["next_attempt"],2)
        with CouncilAttemptStore(":memory:") as store:
            self.register(store)
            store.db.execute("PRAGMA main.journal_mode=OFF")
            with self.assertRaisesRegex(ValueError,"durability"):
                self.reserve(store)
            self.assertFalse(store.db.in_transaction)
            store.db.execute("PRAGMA main.journal_mode=MEMORY")
            self.assertEqual(self.reserve(store)["attempt"],1)
