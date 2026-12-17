import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexus_exchange.genesis_diagnostic import run_diagnostic, FORMAT
from nexus_exchange.lead_store import _digest,_json


class GenesisDiagnosticTests(unittest.TestCase):
    def test_complete_isolated_lifecycle_and_determinism(self):
        with patch("nexus_exchange.sam_search._request",side_effect=AssertionError("network not permitted")) as real_transport:
            first=run_diagnostic(confirmed=True)
            second=run_diagnostic(confirmed=True)
            real_transport.assert_not_called()
        self.assertEqual(first,second)
        self.assertEqual(first["format"],FORMAT)
        self.assertEqual(first["fixture_transport_calls"],1)
        self.assertEqual(first["external_requests"],0)
        self.assertEqual(first["council_attempts"],2)
        self.assertEqual(first["assumption_references"],17)
        self.assertEqual(first["independently_verified_assumptions"],0)
        self.assertEqual(first["correspondence_event_count"],1)
        self.assertRegex(first["correspondence_thread_id"],r"^[0-9a-f]{64}$")
        self.assertRegex(first["correspondence_head_sha256"],r"^[0-9a-f]{64}$")
        self.assertNotEqual(first["correspondence_thread_id"],first["correspondence_head_sha256"])
        for step in ("CORRESPONDENCE_SCOPE_PINNED","CORRESPONDENCE_REPLAY_DENIED",
                     "CORRESPONDENCE_BACKUP_INVENTORY","DURABLE_CORRESPONDENCE_HISTORY",
                     "RESTORED_CORRESPONDENCE_HISTORICAL_ONLY"):
            self.assertIn(step,first["checks"])
        self.assertRegex(first["scout_review_scope_sha256"],r"^[0-9a-f]{64}$")
        self.assertRegex(first["scout_review_sha256"],r"^[0-9a-f]{64}$")
        for step in ("SCOPED_REVIEW_BOUND","SCOPED_LOCAL_EXPORT","SCOPED_OBLIGATION_PROVENANCE",
                     "SCOPED_PROVENANCE_RECOVERED","RESTORED_SCOPED_REVIEW_HISTORICAL_ONLY"):
            self.assertIn(step,first["checks"])
        self.assertEqual(first["modeled_pre_payment_exposure_cents"],0)
        self.assertEqual(first["modeled_probability_adjusted_net_cents"],12000)
        self.assertEqual(first["hypothetical_received_cents"],20000)
        self.assertEqual(first["hypothetical_outstanding_cents"],0)
        self.assertEqual(first["hypothetical_protected_reserve_cents"],5000)
        self.assertEqual(first["hypothetical_reinvestment_cents"],15000)
        for step in ("CAPABILITY_FOCUS","COUNCIL_MISSING_EVIDENCE","COUNCIL_REVIEW_ONLY",
                     "ACTUAL_LOCAL_ARTIFACT","NO_OVERWRITE","DUPLICATE_AND_OVERPAYMENT_DENIED",
                     "VERIFIED_BACKUP_RESTORE","RESTART_REQUIRES_RESUME","DURABLE_COUNCIL_AUDIT","DURABLE_OBLIGATION_AND_RECEIPTS",
                     "FUTURE_RECEIPT_EXCLUDED","PROTECTED_RESERVE_MODEL","FINAL_LEDGER_STABLE"):
            self.assertIn(step,first["checks"])
        for flag in ("buyer_accepted","contract_awarded","invoice_issued","payment_received",
                     "revenue_realized","funds_available","zero_capital_verified","external_authority",
                     "execution_eligible","reinvestment_authorized","release_eligible"):
            self.assertIs(first[flag],False)
        self.assertEqual(first["report_sha256"],
            _digest(_json({k:v for k,v in first.items() if k!="report_sha256"})))

    def test_diagnostic_rejects_wrong_ranked_observation_before_council(self):
        from nexus_exchange.review_ranking import RankingStore
        from nexus_exchange.runtime_guard import RuntimeGuard
        real = RankingStore.rank_review

        def wrong_context(store, **kwargs):
            result = real(store, **kwargs)
            result["rows"][0]["context"] = result["rows"][1]["context"]
            return result

        with patch.object(RankingStore, "rank_review", wrong_context), \
             patch.object(RuntimeGuard, "council_action") as council:
            with self.assertRaisesRegex(RuntimeError, "GENESIS_DIAGNOSTIC_RANKED_CONTEXT"):
                run_diagnostic(confirmed=True)
            council.assert_not_called()

    def test_diagnostic_rejects_premature_council_advance_before_operator(self):
        from nexus_exchange.runtime_guard import RuntimeGuard
        real = RuntimeGuard.council_action

        def premature(guard, operation, plan_id, **kwargs):
            result = real(guard, operation, plan_id, **kwargs)
            if operation == "run_once" and result["review"]["status"] == "NEEDS_EVIDENCE":
                return dict(result, review=dict(result["review"], status="ADVANCE_REVIEW_ONLY"))
            return result

        with patch.object(RuntimeGuard, "council_action", premature), \
             patch.object(RuntimeGuard, "operator_action") as operator:
            with self.assertRaisesRegex(RuntimeError, "GENESIS_DIAGNOSTIC_COUNCIL_MISSING_EVIDENCE"):
                run_diagnostic(confirmed=True)
            operator.assert_not_called()

    def test_diagnostic_rejects_export_boundary_that_ignores_pins(self):
        from nexus_exchange.runtime_guard import RuntimeGuard
        real=RuntimeGuard.export_scoped_service_files
        def bypass(guard,plan_id,**kwargs):
            pins=kwargs["expected_pins"]
            if pins["expected_artifact"]=="0"*64:
                return {"exported":True}
            return real(guard,plan_id,**kwargs)
        with patch.object(RuntimeGuard,"export_scoped_service_files",bypass):
            with self.assertRaisesRegex(RuntimeError,"GENESIS_DIAGNOSTIC_NEGATIVE_CONTROL_FAILED"):
                run_diagnostic(confirmed=True)

    def test_diagnostic_rejects_export_boundary_that_ignores_confirmation(self):
        from nexus_exchange.runtime_guard import RuntimeGuard
        real=RuntimeGuard.export_scoped_service_files
        def bypass(guard,plan_id,**kwargs):
            if kwargs["confirmed"] is False:
                return {"exported":True}
            return real(guard,plan_id,**kwargs)
        with patch.object(RuntimeGuard,"export_scoped_service_files",bypass):
            with self.assertRaisesRegex(RuntimeError,"GENESIS_DIAGNOSTIC_NEGATIVE_CONTROL_FAILED"):
                run_diagnostic(confirmed=True)

    def test_diagnostic_detects_backup_verifier_accepting_corruption(self):
        from nexus_exchange.database_backup import verify_backup
        def bypass(directory):
            if directory.name=="damaged-backup":
                return {}
            return verify_backup(directory)
        with patch("nexus_exchange.genesis_diagnostic.verify_backup",side_effect=bypass):
            with self.assertRaisesRegex(RuntimeError,"GENESIS_DIAGNOSTIC_NEGATIVE_CONTROL_FAILED"):
                run_diagnostic(confirmed=True)

    def test_diagnostic_detects_restore_accepting_corruption(self):
        from nexus_exchange.database_backup import restore_backup
        def bypass(source,destination,**kwargs):
            if source.name=="damaged-backup":
                return {}
            return restore_backup(source,destination,**kwargs)
        with patch("nexus_exchange.genesis_diagnostic.restore_backup",side_effect=bypass):
            with self.assertRaisesRegex(RuntimeError,"GENESIS_DIAGNOSTIC_NEGATIVE_CONTROL_FAILED"):
                run_diagnostic(confirmed=True)

    def test_diagnostic_detects_partial_output_on_rejected_restore(self):
        from nexus_exchange.database_backup import restore_backup
        def bypass(source,destination,**kwargs):
            if source.name=="damaged-backup":
                destination.mkdir()
                raise ValueError("owned failed restore with partial output")
            return restore_backup(source,destination,**kwargs)
        with patch("nexus_exchange.genesis_diagnostic.restore_backup",side_effect=bypass):
            with self.assertRaisesRegex(RuntimeError,"GENESIS_DIAGNOSTIC_DAMAGED_RESTORE_NO_OUTPUT"):
                run_diagnostic(confirmed=True)

    def test_requires_exact_confirmation_before_filesystem(self):
        with patch("nexus_exchange.genesis_diagnostic.TemporaryDirectory") as directory:
            for value in (None,False,1,"true"):
                with self.assertRaises(PermissionError):
                    run_diagnostic(confirmed=value)
            directory.assert_not_called()

    def test_failure_cleans_isolated_directory_and_withholds_report(self):
        created=[]
        def scratch(*args,**kwargs):
            result=TemporaryDirectory(*args,**kwargs)
            created.append(Path(result.name))
            return result
        with patch("nexus_exchange.genesis_diagnostic.TemporaryDirectory",side_effect=scratch), \
             patch("nexus_exchange.csv_workspace.CsvWorkspace.export",side_effect=ValueError("owned fixture failure")):
            with self.assertRaisesRegex(ValueError,"owned fixture failure"):
                run_diagnostic(confirmed=True)
        self.assertEqual(len(created),1)
        self.assertFalse(created[0].exists())


if __name__=="__main__":
    unittest.main()
