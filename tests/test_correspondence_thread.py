import copy
import unittest
from datetime import timedelta
from unittest.mock import patch

from nexus_exchange.operator_recipients import prepare_recipient
from nexus_exchange.correspondence_thread import open_thread, append_event, validate_thread
from test_operator_recipients import draft, contact, REFERENCE
from test_operator_drafts import NOW


class CorrespondenceThreadTests(unittest.TestCase):
    def setUp(self):
        self.draft = draft()
        self.recipient = prepare_recipient(self.draft, contact(),
            organization_name="Synthetic supplier", evidence_reference=REFERENCE,
            now=NOW, halted=False)
        self.thread = open_thread(self.draft, self.recipient, now=NOW,
                                  confirmed=True, halted=False)

    def append(self, thread=None, **changes):
        thread = self.thread if thread is None else thread
        args = dict(kind="SIMULATED_REPLY", evidence_reference="sha256:"+"b"*64+";bytes:24",
                    now=NOW+timedelta(seconds=1), expected_head=thread["head_sha256"],
                    confirmed=True, halted=False)
        args.update(changes)
        return append_event(self.draft, self.recipient, thread, **args)

    def test_chain_is_deterministic_and_original_unchanged(self):
        first = self.append()
        self.assertEqual(first, self.append())
        self.assertEqual(self.thread["events"], [])
        second = self.append(first, kind="LOCAL_FOLLOWUP_DRAFT",
                            evidence_reference="sha256:"+"c"*64+";bytes:12")
        self.assertEqual(second["events"][1]["parent_sha256"], first["head_sha256"])
        self.assertEqual(second, validate_thread(self.draft, self.recipient, second, halted=False))
        for flag in ("external_authority", "send_enabled", "delivery_verified",
                     "reply_authenticated", "commitment_enabled"):
            self.assertIs(second[flag], False)

    def test_stale_head_and_duplicate_reference(self):
        first = self.append()
        with self.assertRaises(ValueError):
            self.append(first, expected_head=self.thread["head_sha256"])
        with self.assertRaises(ValueError):
            self.append(first)

    def test_forbidden_event_kinds_and_invalid_evidence(self):
        for kind in ("SENT", "DELIVERED", "SIGNED", "PAID", "AUTHENTIC_REPLY", None, []):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                self.append(kind=kind)
        with self.assertRaises(ValueError):
            self.append(evidence_reference="file:///secret")

    def test_confirm_and_halt_fail_closed(self):
        for state in (True, None, 0):
            with self.assertRaises(PermissionError):
                self.append(halted=state)
            with self.assertRaises(PermissionError):
                validate_thread(self.draft, self.recipient, self.thread, halted=state)
        for confirmation in (False, None, 1):
            with self.assertRaises(PermissionError):
                self.append(confirmed=confirmation)
            with self.assertRaises(PermissionError):
                open_thread(self.draft, self.recipient, now=NOW, confirmed=confirmation, halted=False)

    def test_scope_and_forgery_rejected(self):
        first = self.append()
        for change in (dict(send_enabled=True), dict(delivery_verified=0),
                       dict(recipient_id="e"*64), dict(head_sha256="e"*64)):
            with self.assertRaises(ValueError):
                validate_thread(self.draft, self.recipient, dict(first, **change), halted=False)
        with self.assertRaises(ValueError):
            validate_thread(draft(region="US-NY"), self.recipient, first, halted=False)
        altered = copy.deepcopy(first)
        altered["events"][0]["sequence"] = True
        with self.assertRaises(ValueError):
            validate_thread(self.draft, self.recipient, altered, halted=False)
        altered = copy.deepcopy(first)
        altered["events"][0]["evidence_reference"] = "sha256:"+"f"*64+";bytes:24"
        with self.assertRaises(ValueError):
            validate_thread(self.draft, self.recipient, altered, halted=False)

    def test_time_and_capacity(self):
        with self.assertRaises(ValueError):
            self.append(now=NOW-timedelta(seconds=1))
        with self.assertRaises(ValueError):
            open_thread(self.draft, self.recipient, now=NOW+timedelta(days=2),
                        confirmed=True, halted=False)
        first = self.append()
        with patch("nexus_exchange.correspondence_thread.MAX_EVENTS", 1):
            with self.assertRaises(ValueError):
                self.append(first, evidence_reference="sha256:"+"c"*64+";bytes:12")

    def test_no_raw_content_or_external_claims(self):
        result = self.append(kind="LOCAL_EVIDENCE_DECLARATION")
        self.assertNotIn("quotes@example.org", str(result))
        self.assertNotIn("source_url", str(result))
        bad = copy.deepcopy(result)
        bad["events"][0]["body"] = "untrusted raw message"
        with self.assertRaises(ValueError):
            validate_thread(self.draft, self.recipient, bad, halted=False)


class DurableCorrespondenceTests(unittest.TestCase):
    def setUp(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)/"threads.sqlite3"
        self.draft=draft()
        self.recipient=prepare_recipient(self.draft,contact(),organization_name="Synthetic supplier",
            evidence_reference=REFERENCE,now=NOW,halted=False)

    def test_reopen_and_compare_append_no_reset(self):
        from nexus_exchange.correspondence_thread import ThreadStore
        with ThreadStore(self.path) as first, ThreadStore(self.path,existing_only=True) as second:
            opened=first.open(self.draft,self.recipient,now=NOW,confirmed=True,halted=False)
            args=dict(kind="SIMULATED_REPLY",evidence_reference="sha256:"+"b"*64+";bytes:24",
                      now=NOW+timedelta(seconds=1),expected_head=opened["head_sha256"],
                      confirmed=True,halted=False)
            latest=first.append(self.draft,self.recipient,**args)
            with self.assertRaises(ValueError):
                second.append(self.draft,self.recipient,**args)
            self.assertEqual(second.open(self.draft,self.recipient,now=args["now"],
                confirmed=True,halted=False),latest)
        with ThreadStore(self.path,existing_only=True) as restored:
            self.assertEqual(restored.get(self.draft,self.recipient,halted=False),latest)
            self.assertFalse(latest["external_authority"])

    def test_scope_confirmation_capacity_and_tamper(self):
        from nexus_exchange.correspondence_thread import ThreadStore
        with self.assertRaises(ValueError):
            ThreadStore(self.path,existing_only=True)
        self.assertFalse(self.path.exists())
        with ThreadStore(self.path) as store:
            with self.assertRaises(PermissionError):
                store.open(self.draft,self.recipient,now=NOW,confirmed=1,halted=False)
            self.assertIsNone(store.get(self.draft,self.recipient,halted=False))
            store.open(self.draft,self.recipient,now=NOW,confirmed=True,halted=False)
            other=prepare_recipient(self.draft,contact(email="sales@example.org"),
                organization_name="Synthetic supplier",evidence_reference=REFERENCE,now=NOW,halted=False)
            self.assertIsNone(store.get(self.draft,other,halted=False))
            with patch("nexus_exchange.correspondence_thread.MAX_THREADS",1):
                with self.assertRaises(ValueError):
                    store.open(self.draft,other,now=NOW,confirmed=True,halted=False)
            with self.assertRaises(PermissionError):
                store.get(self.draft,self.recipient,halted=True)
            store.db.execute("UPDATE operator_threads_v1 SET head_sha256=?",("f"*64,))
            with self.assertRaises(ValueError):
                store.get(self.draft,self.recipient,halted=False)

    def test_invalid_append_rolls_back_without_claiming_delivery(self):
        from nexus_exchange.correspondence_thread import ThreadStore
        with ThreadStore(self.path) as store:
            opened=store.open(self.draft,self.recipient,now=NOW,confirmed=True,halted=False)
            args=dict(kind="DELIVERED",evidence_reference=REFERENCE,now=NOW,
                      expected_head=opened["head_sha256"],confirmed=True,halted=False)
            with self.assertRaises(ValueError):
                store.append(self.draft,self.recipient,**args)
            self.assertEqual(store.get(self.draft,self.recipient,halted=False),opened)


    def test_storage_byte_bounds_and_types_before_digest(self):
        from nexus_exchange import correspondence_thread as module
        with module.ThreadStore(self.path) as store:
            opened = store.open(self.draft, self.recipient, now=NOW, confirmed=True, halted=False)
            original = store.db.execute("SELECT * FROM operator_threads_v1").fetchone()
            self.assertEqual(store.get(self.draft, self.recipient, halted=False), opened)
            cases = [(column, value) for column in ("thread_id", "head_sha256", "digest")
                     for value in ("x"*65, b"x"*64)]
            cases += [("payload", value) for value in (
                "x"*(module.MAX_THREAD_PAYLOAD+1),
                "é"*(module.MAX_THREAD_PAYLOAD//2+1),
                "{}\x00"+"x"*module.MAX_THREAD_PAYLOAD, b"{}", "é")]
            for column, value in cases:
                with self.subTest(column=column, value_type=type(value), size=len(value)):
                    store.db.execute("DELETE FROM operator_threads_v1")
                    store.db.execute("INSERT INTO operator_threads_v1 VALUES (?,?,?,?,?,?)", original)
                    store.db.execute("UPDATE operator_threads_v1 SET "+column+"=?", (value,))
                    with patch.object(module, "_digest", wraps=module._digest) as digest:
                        with self.assertRaisesRegex(ValueError, "^thread storage integrity mismatch$"):
                            store.get(self.draft, self.recipient, halted=False)
                        digest.assert_not_called()
                    with self.assertRaisesRegex(ValueError, "^thread storage integrity mismatch$"):
                        store.open(self.draft, self.recipient, now=NOW, confirmed=True, halted=False)
                    self.assertFalse(store.db.in_transaction)
                    with self.assertRaisesRegex(ValueError, "^thread storage integrity mismatch$"):
                        store.append(self.draft, self.recipient, kind="SIMULATED_REPLY",
                            evidence_reference=REFERENCE, now=NOW, expected_head=opened["head_sha256"],
                            confirmed=True, halted=False)
                    self.assertFalse(store.db.in_transaction)
                    self.assertEqual(store.db.execute("SELECT "+column+" FROM operator_threads_v1").fetchone()[0], value)

    def test_open_rejects_suppression_and_temporary_shadow(self):
        from nexus_exchange.correspondence_thread import ThreadStore
        with ThreadStore(self.path) as store:
            for statement, cleanup, error in (
                ("CREATE TRIGGER bad BEFORE INSERT ON operator_threads_v1 "
                 "BEGIN SELECT RAISE(IGNORE); END", "DROP TRIGGER bad", "trigger"),
                ("CREATE TEMP TRIGGER bad AFTER INSERT ON operator_threads_v1 "
                 "BEGIN DELETE FROM operator_threads_v1; END", "DROP TRIGGER bad", "trigger"),
                ("CREATE TEMP TABLE operator_threads_v1 AS SELECT * FROM main.operator_threads_v1",
                 "DROP TABLE temp.operator_threads_v1", "shadow"),
            ):
                with self.subTest(error=error, statement=statement):
                    store.db.execute(statement)
                    try:
                        with self.assertRaisesRegex(ValueError, "unexpected thread storage "+error):
                            store.open(self.draft,self.recipient,now=NOW,confirmed=True,halted=False)
                        self.assertFalse(store.db.in_transaction)
                        self.assertEqual(store.db.execute(
                            "SELECT COUNT(*) FROM main.operator_threads_v1").fetchone()[0],0)
                    finally:
                        store.db.execute(cleanup)
            opened=store.open(self.draft,self.recipient,now=NOW,confirmed=True,halted=False)
            self.assertEqual(store.get(self.draft,self.recipient,halted=False),opened)

    def test_append_rejects_rewrite_and_preserves_prior_chain(self):
        from nexus_exchange.correspondence_thread import ThreadStore
        with ThreadStore(self.path) as store:
            opened=store.open(self.draft,self.recipient,now=NOW,confirmed=True,halted=False)
            args=dict(kind="SIMULATED_REPLY",evidence_reference="sha256:"+"b"*64+";bytes:24",
                      now=NOW+timedelta(seconds=1),expected_head=opened["head_sha256"],
                      confirmed=True,halted=False)
            for statement in (
                "CREATE TRIGGER bad BEFORE UPDATE ON operator_threads_v1 "
                "BEGIN SELECT RAISE(IGNORE); END",
                "CREATE TRIGGER bad AFTER UPDATE ON operator_threads_v1 "
                "WHEN NEW.payload != '{}' BEGIN UPDATE operator_threads_v1 SET payload='{}'; END",
            ):
                with self.subTest(statement=statement):
                    store.db.execute(statement)
                    try:
                        with self.assertRaisesRegex(ValueError,"unexpected thread storage trigger"):
                            store.append(self.draft,self.recipient,**args)
                        with self.assertRaisesRegex(ValueError,"unexpected thread storage trigger"):
                            store.open(self.draft,self.recipient,now=NOW,confirmed=True,halted=False)
                        self.assertFalse(store.db.in_transaction)
                        self.assertEqual(store.get(self.draft,self.recipient,halted=False),opened)
                    finally:
                        store.db.execute("DROP TRIGGER bad")
            latest=store.append(self.draft,self.recipient,**args)
            self.assertFalse(latest["delivery_verified"])
            self.assertFalse(latest["reply_authenticated"])
        with ThreadStore(self.path,existing_only=True) as store:
            self.assertEqual(store.get(self.draft,self.recipient,halted=False),latest)

    def test_invalid_utf8_in_thread_storage_is_sanitized_and_preserved(self):
        from nexus_exchange.correspondence_thread import ThreadStore
        with ThreadStore(self.path) as store:
            opened = store.open(self.draft, self.recipient, now=NOW,
                                confirmed=True, halted=False)
            args = dict(kind="SIMULATED_REPLY", evidence_reference=REFERENCE,
                        now=NOW, expected_head=opened["head_sha256"],
                        confirmed=True, halted=False)
            for column in ("thread_id", "head_sha256", "payload", "digest"):
                with self.subTest(column=column):
                    original = store.db.execute("SELECT "+column+
                        " FROM main.operator_threads_v1").fetchone()[0]
                    store.db.execute("UPDATE main.operator_threads_v1 SET "+column+
                                     "=CAST(X'FF' AS TEXT)")
                    try:
                        for operation in (
                            lambda: store.get(self.draft, self.recipient, halted=False),
                            lambda: store.open(self.draft, self.recipient, now=NOW,
                                               confirmed=True, halted=False),
                            lambda: store.append(self.draft, self.recipient, **args),
                        ):
                            with self.assertRaisesRegex(ValueError, "^thread storage integrity mismatch$"):
                                operation()
                            self.assertFalse(store.db.in_transaction)
                            self.assertEqual(store.db.execute("SELECT hex("+column+
                                ") FROM main.operator_threads_v1").fetchone()[0], "FF")
                    finally:
                        store.db.execute("UPDATE main.operator_threads_v1 SET "+column+"=?",
                                         (original,))
            self.assertEqual(store.get(self.draft, self.recipient, halted=False), opened)
