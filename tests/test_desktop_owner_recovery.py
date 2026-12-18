"""Owned desktop smoke evidence, separate from the portable Genesis v2 report."""
import unittest
from unittest.mock import patch

from offline_tripwire import forbid_python_network
from nexus_exchange import genesis_diagnostic as genesis
from nexus_exchange.runtime_guard import RuntimeGuard


class DesktopOwnerRecoveryTests(unittest.TestCase):
    def test_requires_literal_confirmation_and_no_caller_controlled_state(self):
        with patch.object(genesis, "TemporaryDirectory") as scratch:
            for value in (None, False, 1, "yes"):
                with self.assertRaises(PermissionError):
                    genesis.run_desktop_diagnostic(confirmed=value)
            with self.assertRaises(TypeError):
                genesis.run_desktop_diagnostic(confirmed=True, directory=".")
            scratch.assert_not_called()

    def test_real_restored_logins_and_cleanup_preserve_portable_report(self):
        login = RuntimeGuard._start_owner_review_with_passphrase
        confirm = RuntimeGuard._confirm_evidence_rfq_review
        roots, outcomes = [], []

        def observe_login(guard, *args):
            roots.append(guard._directory)
            self.assertEqual(guard._directory.name, "restored")
            self.assertTrue(guard._directory.parent.name.startswith("nexus-genesis-owned-"))
            return login(guard, *args)

        def observe_confirmation(guard, *args, **kwargs):
            try:
                result = confirm(guard, *args, **kwargs)
            except PermissionError:
                if "confirmed" not in kwargs:
                    outcomes.append("unconfirmed")
                else:
                    outcomes.append("halted" if guard.is_set() else "denied")
                raise
            outcomes.append("matched")
            return result

        with forbid_python_network(), \
             patch.object(RuntimeGuard, "_start_owner_review_with_passphrase", observe_login), \
             patch.object(RuntimeGuard, "_confirm_evidence_rfq_review", observe_confirmation):
            portable = genesis.run_diagnostic(confirmed=True)
            self.assertEqual(roots, [])
            desktop = genesis.run_desktop_diagnostic(confirmed=True)
        self.assertEqual(portable, desktop)
        self.assertEqual(len(roots), 6)
        self.assertEqual(len(set(roots)), 1)
        self.assertFalse(roots[0].parent.exists())
        self.assertEqual(outcomes, ["matched", "denied", "unconfirmed", "denied",
                                    "halted", "denied", "denied"])

    def test_changed_preview_cannot_be_confirmed_and_temporary_stores_are_removed(self):
        prepare = RuntimeGuard._prepare_evidence_rfq_review
        roots = []

        def alter(guard, **kwargs):
            result = prepare(guard, **kwargs)
            roots.append(guard._directory)
            return dict(result, text=result["text"] + " altered")

        with patch.object(RuntimeGuard, "_prepare_evidence_rfq_review", alter), \
             patch.object(RuntimeGuard, "_confirm_evidence_rfq_review") as confirm:
            with self.assertRaisesRegex(RuntimeError, "OWNER_PREVIEW"):
                genesis.run_desktop_diagnostic(confirmed=True)
            confirm.assert_not_called()
        self.assertEqual(len(roots), 1)
        self.assertFalse(roots[0].parent.exists())

    def test_authority_or_non_boolean_in_result_invalidates_smoke(self):
        confirm = RuntimeGuard._confirm_evidence_rfq_review

        def alter(guard, *args, **kwargs):
            return dict(confirm(guard, *args, **kwargs), send_enabled=0)

        with patch.object(RuntimeGuard, "_confirm_evidence_rfq_review", alter):
            with self.assertRaisesRegex(RuntimeError, "AUTHORITY"):
                genesis.run_desktop_diagnostic(confirmed=True)

    def test_missing_drill_result_cannot_pass(self):
        with patch.object(genesis, "_exercise_restored_review", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "OWNER_DRILL"):
                genesis.run_desktop_diagnostic(confirmed=True)

    def test_login_claiming_external_authority_stops_before_confirmation(self):
        login = RuntimeGuard._start_owner_review_with_passphrase

        def alter(guard, *args):
            return dict(login(guard, *args), external_authority=True)

        with patch.object(RuntimeGuard, "_start_owner_review_with_passphrase", alter), \
             patch.object(RuntimeGuard, "_confirm_evidence_rfq_review") as confirm:
            with self.assertRaisesRegex(RuntimeError, "AUTHORITY"):
                genesis.run_desktop_diagnostic(confirmed=True)
            confirm.assert_not_called()

    def test_restored_followup_requires_exact_text_before_confirmation(self):
        prepare = RuntimeGuard._prepare_followup_review

        def changed(guard, **kwargs):
            return dict(prepare(guard, **kwargs), text="changed")

        with patch.object(RuntimeGuard, "_prepare_followup_review", changed), \
             patch.object(RuntimeGuard, "_confirm_followup_review") as confirm:
            with self.assertRaisesRegex(RuntimeError, "OWNER_FOLLOWUP_PREVIEW"):
                genesis.run_desktop_diagnostic(confirmed=True)
            confirm.assert_not_called()

    def test_restored_followup_cannot_assert_authentication(self):
        confirm = RuntimeGuard._confirm_followup_review

        def changed(guard, *args, **kwargs):
            return dict(confirm(guard, *args, **kwargs), reply_authenticated=True)

        with patch.object(RuntimeGuard, "_confirm_followup_review", changed):
            with self.assertRaisesRegex(RuntimeError, "AUTHORITY"):
                genesis.run_desktop_diagnostic(confirmed=True)
