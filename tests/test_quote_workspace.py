import unittest
import json
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock
from nexus_exchange.operator_workspace import OperatorWorkspace
from nexus_exchange.quote_workspace import QuoteReview, parse_terms
import test_quote_runtime as prior


def terms(entry):
    raw = entry["declaration"]
    return dict(lines=",".join(map(str, raw["line_totals_cents"])),
                tax=str(raw["tax_cents"]), shipping=str(raw["shipping_cents"]),
                fees=str(raw["fees_cents"]), delivery=str(raw["delivery_days"]),
                payment=str(raw["payment_days"]), valid=raw["valid_until"])


def fields(entry):
    raw = entry["supplier"]
    return {k: raw[k] for k in ("scheme", "identifier", "name", "capacity", "source_url", "observed_at")} | {
        "classifications": ",".join(c["scheme"] + ":" + c["code"] for c in raw["classifications"]),
        "regions": ",".join(raw["regions"])}


class QuoteWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.fixture = prior.QuoteRuntimeTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.guard = self.fixture.guard
        self.workspace = OperatorWorkspace(self.fixture.fixture.key,
            action=self.guard.operator_action, blocked_check=self.guard.is_set)
        self.review = QuoteReview(self.workspace)

    def stage(self, entry):
        self.review.stage(entry["draft_id"], entry["recipient_id"], fields(entry), terms(entry))

    def test_local_staging_and_runtime_comparison(self):
        a, b = self.fixture.entry(1, 1000), self.fixture.entry(2, 800)
        self.stage(a)
        with self.assertRaises(ValueError):
            self.stage(a)
        self.stage(b)
        self.assertIn(a["draft_id"], self.review.summary())
        self.assertIn(a["declaration"]["evidence_reference"], self.review.summary())
        for confirmed in (None, False, 1):
            with self.assertRaises(PermissionError):
                self.review.compare(confirmed=confirmed)
        result = self.review.compare(confirmed=True)
        self.assertEqual(result["lowest_declared_total_cents"], 800)
        self.assertFalse(result["supplier_selected"])
        self.guard.set()
        with self.assertRaises(PermissionError):
            self.review.compare(confirmed=True)
        self.review.clear()
        self.guard.resume()
        with self.assertRaises(ValueError):
            self.review.compare(confirmed=True)

    def test_bad_terms_and_result_cannot_be_presented(self):
        a, b = self.fixture.entry(1, 1000), self.fixture.entry(2, 800)
        for change in ({"lines": "1.5"}, {"tax": "-1"}, {"payment": "3651"},
                       {"valid": "2026-11-27"}, {"lines": "1,2"}):
            with self.assertRaises(ValueError):
                parse_terms(dict(terms(a), **change), 1)
        self.stage(a)
        self.stage(b)
        result = self.review.compare(confirmed=True)
        self.workspace.action = Mock(return_value=dict(result, payment_authorized=0))
        with self.assertRaises(ValueError):
            self.review.compare(confirmed=True)
        self.workspace.action.return_value = dict(result, lowest_declared_total_cents=1)
        with self.assertRaises(ValueError):
            self.review.compare(confirmed=True)

    def test_recipient_options_are_exact_scope_and_read_only(self):
        a, b = self.fixture.entry(1, 1000), self.fixture.entry(2, 800)
        expected = dict(draft_id=a["draft_id"], recipient_ids=(a["recipient_id"],),
                        truncated=False)
        self.assertEqual(self.review.recipient_options(a["draft_id"], fields(a)), expected)
        self.assertEqual(self.review.recipient_options(b["draft_id"], fields(b))["recipient_ids"],
                         (b["recipient_id"],))
        self.assertEqual(self.review.summary(), "")
        with self.assertRaises(ValueError):
            self.review.recipient_options(a["draft_id"], fields(b))
        with self.assertRaises(ValueError):
            self.review.stage(a["draft_id"], b["recipient_id"], fields(a), terms(a))
        self.guard.set()
        with self.assertRaises(PermissionError):
            self.review.recipient_options(a["draft_id"], fields(a))

    def test_changed_declaration_cannot_be_staged_or_listed(self):
        a, b = self.fixture.entry(1, 1000), self.fixture.entry(2, 800)
        self.stage(a)
        before = self.review.summary()
        changed = dict(fields(b), capacity="2000.00")
        with self.assertRaises(ValueError):
            self.review.recipient_options(b["draft_id"], changed)
        with self.assertRaises(ValueError):
            self.review.stage(b["draft_id"], b["recipient_id"], changed, terms(b))
        self.assertEqual(self.review.summary(), before)
        self.stage(b)
        self.assertEqual(self.review.compare(confirmed=True)["lowest_declared_total_cents"], 800)

    def test_explicit_history_file_preserves_exact_review_without_overwrite(self):
        a, b = self.fixture.entry(1, 1000), self.fixture.entry(2, 800)
        self.stage(a)
        self.stage(b)
        with TemporaryDirectory() as directory:
            target = Path(directory).resolve() / "review.json"
            with self.assertRaises(ValueError):
                self.review.history_pin()
            result = self.review.compare(confirmed=True)
            pin = self.review.history_pin()
            for confirmed in (None, False, 1):
                with self.assertRaises(PermissionError):
                    self.review.export_history(target, expected_comparison=pin, confirmed=confirmed)
            self.assertFalse(target.exists())
            digest = self.review.export_history(target, expected_comparison=pin, confirmed=True)
            content = target.read_bytes()
            self.assertEqual(digest, hashlib.sha256(content).hexdigest())
            receipt = json.loads(content)
            self.assertEqual(receipt["comparison"], result)
            self.assertIs(receipt["historical_only"], True)
            self.assertIs(receipt["current_decision"], False)
            self.assertIs(receipt["external_authority"], False)
            with self.assertRaises(FileExistsError):
                self.review.export_history(target, expected_comparison=pin, confirmed=True)
            self.assertEqual(target.read_bytes(), content)
            # Windows TEMP can use an 8.3 alias while resolve() expands it.
            # Check the exact directory contents and file identity, not spelling.
            entries = list(Path(directory).iterdir())
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0].name, target.name)
            self.assertTrue(entries[0].samefile(target))

    def test_history_rejects_changed_review_and_halt(self):
        a, b = self.fixture.entry(1, 1000), self.fixture.entry(2, 800)
        self.stage(a)
        self.stage(b)
        result = self.review.compare(confirmed=True)
        pin = self.review.history_pin()
        with TemporaryDirectory() as directory:
            target = Path(directory).resolve() / "review.json"
            self.workspace.action = Mock(return_value=dict(result, lowest_declared_total_cents=801))
            with self.assertRaises(ValueError):
                self.review.export_history(target, expected_comparison=pin, confirmed=True)
            self.assertFalse(target.exists())
            self.workspace.action = self.guard.operator_action
            self.review.compare(confirmed=True)
            pin = self.review.history_pin()
            self.guard.set()
            with self.assertRaises(PermissionError):
                self.review.export_history(target, expected_comparison=pin, confirmed=True)
            self.assertFalse(target.exists())
            self.review.clear()
            self.guard.resume()
            with self.assertRaises(ValueError):
                self.review.history_pin()

    def test_comparison_rejects_numeric_type_substitution(self):
        a, b = self.fixture.entry(1, 1000), self.fixture.entry(2, 800)
        self.stage(a)
        self.stage(b)
        result = self.review.compare(confirmed=True)
        self.workspace.action = Mock(return_value=dict(result, lowest_declared_total_cents=800.0))
        with self.assertRaises(ValueError):
            self.review.compare(confirmed=True)

    def test_inspect_selected_history_files_without_restaging_or_authority(self):
        a, b = self.fixture.entry(1, 1000), self.fixture.entry(2, 800)
        self.stage(a)
        self.stage(b)
        result = self.review.compare(confirmed=True)
        before = self.review.summary()
        with TemporaryDirectory() as directory:
            target = Path(directory).resolve() / "history.json"
            self.review.export_history(target, expected_comparison=self.review.history_pin(),
                                       confirmed=True)
            original = target.read_bytes()
            rows = self.review.inspect_history_files((target, target))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["scope_sha256"], result["scope_sha256"])
            self.assertEqual(rows[0]["lowest_declared_total_cents"], 800)
            self.assertEqual(rows[0]["current_status"], "NOT_REVALIDATED")
            self.assertIs(rows[0]["execution_eligible"], False)
            self.assertNotIn("rows", rows[0])
            self.assertEqual(target.read_bytes(), original)
            self.assertEqual(self.review.summary(), before)
            with self.assertRaises(ValueError):
                self.review.history_pin()
            other_plan = "f"*64 if self.workspace.plan_id != "f"*64 else "e"*64
            foreign = QuoteReview(OperatorWorkspace(other_plan, action=Mock(),
                                  blocked_check=self.guard.is_set))
            with self.assertRaisesRegex(ValueError, "outside selected saved plan"):
                foreign.inspect_history_files([target])
            foreign.workspace.action.assert_not_called()

    def test_history_file_batch_rejects_invalid_inputs_and_halt(self):
        a, b = self.fixture.entry(1, 1000), self.fixture.entry(2, 800)
        self.stage(a)
        self.stage(b)
        self.review.compare(confirmed=True)
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            good = root / "history.json"
            self.review.export_history(good, expected_comparison=self.review.history_pin(),
                                       confirmed=True)
            bad = root / "bad.json"
            bad.write_bytes(b"{}")
            large = root / "large.json"
            large.write_bytes(b"x" * (64*1024+1))
            for paths in ([], [good]*65, [good, bad], [large], ["relative.json"]):
                with self.subTest(count=len(paths)), self.assertRaises(ValueError):
                    self.review.inspect_history_files(paths)
            self.guard.set()
            with self.assertRaises(PermissionError):
                self.review.inspect_history_files([good])


    def test_retained_history_controls_use_exact_plan_and_confirmation(self):
        a, b = self.fixture.entry(1, 1000), self.fixture.entry(2, 800)
        self.stage(a)
        self.stage(b)
        self.review.compare(confirmed=True)
        original_action = self.workspace.action

        def route(action, plan, **inputs):
            if action.startswith("quote_history_"):
                return self.guard.quote_history_action(action.removeprefix("quote_history_"), plan, **inputs)
            return original_action(action, plan, **inputs)

        self.workspace.action = route
        with TemporaryDirectory() as directory:
            target = Path(directory).resolve() / "receipt.json"
            self.review.export_history(target, expected_comparison=self.review.history_pin(), confirmed=True)
            documents, preview = self.review._read_history_files([target])
            self.assertEqual(self.review.retained_history(), [])
            for confirmation in (None, False, 1):
                with self.assertRaises(PermissionError):
                    self.review.retain_history(documents, confirmed=confirmation)
            self.assertEqual(self.review.retained_history(), [])
            target.write_bytes(b"{}")  # Retention uses the exact inspected bytes, not a second file read.
            rows = self.review.retain_history(documents, confirmed=True)
            self.assertEqual(rows, preview)
            self.assertEqual(self.review.retained_history(), preview)
            for field in ("receipt_sha256", "scope_sha256", "snapshot_sha256"):
                self.assertEqual(self.review.search_retained_history(rows[0][field][:8]), preview)
            self.assertEqual(self.review.search_retained_history(""), preview)
            missing = next(c*64 for c in "0123456789abcdef"
                           if all(c*64 != rows[0][field] for field in
                                  ("receipt_sha256", "scope_sha256", "snapshot_sha256")))
            self.assertEqual(self.review.search_retained_history(missing), [])
            with self.assertRaises(ValueError):
                self.review.search_retained_history("invalid")
            self.assertEqual(self.review.retain_history(documents, confirmed=True), preview)
            key = rows[0]["receipt_sha256"]
            with self.assertRaises(PermissionError):
                self.review.forget_history(key, confirmed=1)
            with self.assertRaises(ValueError):
                self.review.history_pin()
            self.assertEqual(self.review.forget_history(key, confirmed=True), [])
            self.assertEqual(self.review.retained_history(), [])
            self.assertEqual(target.read_bytes(), b"{}")
            self.guard.set()
            with self.assertRaises(PermissionError):
                self.review.retained_history()
            with self.assertRaises(PermissionError):
                self.review.search_retained_history("")

    def test_retained_projection_rejects_forged_authority_or_lineage(self):
        a, b = self.fixture.entry(1, 1000), self.fixture.entry(2, 800)
        self.stage(a)
        self.stage(b)
        self.review.compare(confirmed=True)
        with TemporaryDirectory() as directory:
            target = Path(directory).resolve() / "receipt.json"
            self.review.export_history(target, expected_comparison=self.review.history_pin(), confirmed=True)
            row = self.review.inspect_history_files([target])[0]
            for change in ({"external_authority": True}, {"plan_id": "f"*64},
                           {"snapshot_observations": True}, {"scope_snapshots": 2},
                           {"supersession_status": "CURRENT"}, {"quote_count": True}):
                self.workspace.action = Mock(return_value=[dict(row, **change)])
                with self.subTest(change=change), self.assertRaises(ValueError):
                    self.review.retained_history()

    def test_council_history_display_rechecks_exact_staged_scope_and_memory(self):
        from nexus_exchange.advisory_attempts import DB_NAME
        a, b = self.fixture.entry(1, 1000), self.fixture.entry(2, 800)
        self.stage(a)
        self.stage(b)
        result = self.review.compare(confirmed=True)
        original_action = self.workspace.action

        def route(action, plan, **inputs):
            if action.startswith("quote_history_"):
                return self.guard.quote_history_action(action.removeprefix("quote_history_"), plan, **inputs)
            return original_action(action, plan, **inputs)

        self.workspace.action = route
        with TemporaryDirectory() as directory:
            target = Path(directory).resolve() / "receipt.json"
            self.review.export_history(target, expected_comparison=self.review.history_pin(), confirmed=True)
            documents, _ = self.review._read_history_files([target])
            retained = self.review.retain_history(documents, confirmed=True)
            for confirmed in (None, False, 1):
                with self.assertRaises(PermissionError):
                    self.review.council_history_context(confirmed=confirmed)
            self.review.compare(confirmed=True)
            text = self.review.council_history_context(confirmed=True)
            self.assertIn("Historical matching receipts: 1", text)
            self.assertIn(retained[0]["receipt_sha256"], text)
            self.assertIn(result["scope_sha256"], text)
            self.assertNotIn("quotes@example.org", text)
            self.assertNotIn("SYNTHETIC-1", text)
            self.assertFalse((self.fixture.fixture.directory / DB_NAME).exists())
            with self.assertRaises(ValueError):
                self.review.history_pin()
            self.review.forget_history(retained[0]["receipt_sha256"], confirmed=True)
            self.assertIn("Historical matching receipts: 0",
                          self.review.council_history_context(confirmed=True))
            self.guard.set()
            with self.assertRaises(PermissionError):
                self.review.council_history_context(confirmed=True)

    def test_council_history_display_rejects_rehashed_authority_and_changed_recall(self):
        from nexus_exchange.local_advisory import _digest
        a, b = self.fixture.entry(1, 1000), self.fixture.entry(2, 800)
        self.stage(a)
        self.stage(b)
        original = self.workspace.action

        def route(action, plan, **inputs):
            if action.startswith("quote_history_"):
                return self.guard.quote_history_action(action.removeprefix("quote_history_"), plan, **inputs)
            return original(action, plan, **inputs)

        self.workspace.action = route
        good = route("quote_history_council_recall", self.workspace.plan_id,
                     entries=[a, b], limit=8, confirmed=True)
        import copy
        for changed in ("authority", "count", "comparison"):
            forged = copy.deepcopy(good)
            if changed == "authority":
                forged["council"]["dispatch_enabled"] = True
                packet = forged["council"]
                packet["packet_sha256"] = _digest({k:v for k,v in packet.items() if k != "packet_sha256"})
            else:
                history = forged["history"]
                if changed == "count":
                    recall = history["recall"]
                    recall["matching_receipts"] = 1
                    recall["recall_sha256"] = _digest({k:v for k,v in recall.items() if k != "recall_sha256"})
                else:
                    history["rechecked_comparison_sha256"] = "f"*64
                history["context_sha256"] = _digest({k:v for k,v in history.items() if k != "context_sha256"})
            forged["context_sha256"] = _digest({k:v for k,v in forged.items() if k != "context_sha256"})
            def substituted(action, plan, **inputs):
                if action == "quote_history_council_recall":
                    return forged
                return route(action, plan, **inputs)
            self.workspace.action = substituted
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                self.review.council_history_context(confirmed=True)

    def _history_advisory_route(self):
        original = self.workspace.action

        def route(action, plan, **inputs):
            if action == "advisory_history_prepare":
                return self.guard.prepare_advisory_process(plan, **inputs)
            if action == "advisory_history_start":
                return self.guard.start_prepared_advisory_process(plan, **inputs)
            return original(action, plan, **inputs)

        self.workspace.action = Mock(side_effect=route)
        return self.workspace.action

    def test_history_advisory_decline_and_changed_stage_never_reserve(self):
        from nexus_exchange.advisory_attempts import DB_NAME
        a, b = self.fixture.entry(1, 1000), self.fixture.entry(2, 800)
        self.stage(a)
        self.stage(b)
        action = self._history_advisory_route()
        for consent in (False, None, 1, "yes"):
            self.assertIsNone(self.review.launch_history_advisory(lambda preview: consent))
        def restage(preview):
            self.review.clear()
            self.stage(a)
            self.stage(b)
            return True
        with self.assertRaisesRegex(ValueError, "staged declarations changed"):
            self.review.launch_history_advisory(restage)
        self.assertFalse(any(call.args[0] == "advisory_history_start" for call in action.call_args_list))
        self.assertFalse((self.fixture.fixture.directory / DB_NAME).exists())
        self.assertFalse(self.guard.advisory_process_pending())

    def test_history_advisory_rejects_forged_preview_before_consent(self):
        from copy import deepcopy
        a, b = self.fixture.entry(1, 1000), self.fixture.entry(2, 800)
        self.stage(a)
        self.stage(b)
        action = self._history_advisory_route()
        original = action.side_effect
        confirm = Mock(return_value=True)
        for field, value in (("rfq_scope_sha256", "f"*64), ("external_authority", True)):
            def substituted(operation, plan, **inputs):
                result = original(operation, plan, **inputs)
                if operation == "advisory_history_prepare":
                    result = deepcopy(result)
                    result["history_pin"][field] = value
                return result
            action.side_effect = substituted
            with self.assertRaises(ValueError):
                self.review.launch_history_advisory(confirm)
        confirm.assert_not_called()
        self.assertFalse(self.guard.advisory_process_pending())

    def test_history_advisory_dispatch_and_root_completion_pin(self):
        from copy import deepcopy
        from nexus_exchange.council_workspace import validate_advisory_completion
        from nexus_exchange.local_advisory import _digest
        a, b = self.fixture.entry(1, 1000), self.fixture.entry(2, 800)
        self.stage(a)
        self.stage(b)
        self._history_advisory_route()
        consented = []

        def confirm(preview):
            consented.append(deepcopy(preview["history_pin"]))
            preview["history_pin"]["scope_history_sha256"] = "f"*64
            return True

        try:
            ticket = self.review.launch_history_advisory(confirm)
            self.assertEqual(ticket["history_pin"], consented[0])
            report = self.fixture._collect_advice()
            self.assertIs(validate_advisory_completion(report, ticket), report)
            self.assertEqual(report["review"]["history_pin"], consented[0])
            for missing in (True, False):
                changed = deepcopy(report)
                if missing:
                    changed["review"].pop("history_pin")
                else:
                    changed["review"]["history_pin"]["scope_history_sha256"] = "f"*64
                changed["attempts"][-1]["review_sha256"] = _digest(changed["review"])
                with self.assertRaises(ValueError):
                    validate_advisory_completion(changed, ticket)
            unbound = dict(ticket)
            unbound.pop("history_pin")
            with self.assertRaises(ValueError):
                validate_advisory_completion(report, unbound)
        finally:
            self.fixture._drain_advice()
