import copy
from contextlib import closing
import unittest
from datetime import timedelta
from unittest.mock import patch

import test_deliverable_obligations as prior
from nexus_exchange.simulated_receivables import InvoiceStore,build_invoice,MAX_RECEIPTS
from nexus_exchange.scenario_store import ScenarioStore
from nexus_exchange.owner_profile import ProfileStore
from test_owner_profile import profile


class SimulatedReceivablesTests(unittest.TestCase):
    def setUp(self):
        self.fixture=prior.ObligationTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.guard=self.fixture.guard
        self.plan=self.fixture.plan
        self.path=self.fixture.directory/"operator-simulated-invoices.sqlite3"
        self.now=self.fixture.fixture.fixture.now
        self.issue=self.now.date().isoformat()
        self.obligation=self.fixture.register()

    def accept_note(self):
        self.obligation=self.fixture.note(self.obligation)
        return self.obligation

    def preview(self,**changes):
        args=dict(obligation_id=self.obligation["obligation_id"],
                  expected_obligation_head=self.obligation["head_sha256"],issue_date=self.issue)
        args.update(changes)
        return self.guard.simulated_invoice_action("preview",self.plan,**args)

    def create(self,invoice=None,**changes):
        if invoice is None:
            invoice=self.preview()
        args=dict(obligation_id=self.obligation["obligation_id"],
                  expected_obligation_head=self.obligation["head_sha256"],issue_date=invoice["issue_date"],
                  expected_invoice_id=invoice["invoice_id"],confirmed=True)
        args.update(changes)
        return self.guard.simulated_invoice_action("create",self.plan,**args)

    def payment(self,record,amount="50.00",ref="SIM-FIRST",**changes):
        args=dict(invoice_id=record["invoice"]["invoice_id"],expected_head=record["head_sha256"],
                  sim_reference=ref,amount=amount,paid_on=self.issue,confirmed=True)
        args.update(changes)
        return self.guard.simulated_invoice_action("payment",self.plan,**args)

    def history(self,record):
        return self.guard.simulated_invoice_action("history",self.plan,invoice_id=record["invoice"]["invoice_id"])

    def test_held_lifecycle_uses_exact_retained_history(self):
        from nexus_exchange.finance_workspace import FinanceWorkspace
        def inspect(**changes):
            args=dict(obligation_id=self.obligation["obligation_id"],
                      expected_obligation_head=self.obligation["head_sha256"],as_of=self.issue)
            args.update(changes)
            return self.guard.simulated_invoice_action("lifecycle",self.plan,**args)
        empty=inspect()
        self.assertEqual(empty["stages"]["acceptance"],"NO_LOCAL_CLAIM")
        self.assertEqual(empty["stages"]["collection"],"NO_LOCAL_SIMULATION")
        self.assertFalse(self.path.exists())
        self.accept_note()
        accepted=inspect()
        self.assertEqual(accepted["stages"]["acceptance"],"ACCEPTANCE_CLAIM_UNVERIFIED")
        record=self.create()
        workspace=FinanceWorkspace(self.obligation,action=self.guard.simulated_invoice_action,
                                   blocked_check=self.guard.is_set)
        self.assertEqual(workspace.refresh(),record)
        self.assertEqual(workspace.lifecycle(self.issue),inspect())
        self.assertEqual(inspect()["stages"]["collection"],"MODEL_UNPAID")
        partial=self.payment(record,"50","SIM-LIFECYCLE1")
        self.assertEqual(inspect()["stages"]["collection"],"MODEL_PARTIAL")
        with self.assertRaises(ValueError):
            workspace.lifecycle(self.issue)
        self.assertIsNone(workspace.record)
        final=self.payment(partial,"150","SIM-LIFECYCLE2")
        before=self.path.read_bytes()
        report=inspect()
        self.assertEqual(report["stages"]["collection"],"MODEL_SETTLED")
        self.assertEqual(report["receipt_head_sha256"],final["head_sha256"])
        self.assertEqual(report,inspect())
        for flag in ("external_authority","payment_received","revenue_realized",
                     "commercial_delivery_completed","funds_available"):
            self.assertIs(report[flag],False)
        self.assertEqual(self.path.read_bytes(),before)
        self.fixture.evidence.write_bytes(b"synthetic revised requirements")
        self.obligation=self.fixture.note(self.obligation,kind="revision_request_noted")
        held=inspect()
        self.assertEqual(held["stages"]["collection"],"HISTORICAL_MODEL_HELD")
        with self.assertRaises(ValueError):
            inspect(expected_obligation_head="0"*64)
        self.guard.set()
        with self.assertRaises(PermissionError):
            inspect()

    def test_held_lifecycle_rejects_changed_second_read(self):
        self.accept_note()
        original=self.create()
        changed=copy.deepcopy(original)
        changed["head_sha256"]="0"*64
        args=dict(obligation_id=self.obligation["obligation_id"],
                  expected_obligation_head=self.obligation["head_sha256"],as_of=self.issue)
        with patch.object(InvoiceStore,"find",side_effect=[original,changed]):
            with self.assertRaisesRegex(ValueError,"lifecycle history changed"):
                self.guard.simulated_invoice_action("lifecycle",self.plan,**args)
        self.assertEqual(self.history(original),original)

    def test_requires_acceptance_claim_but_never_verifies_buyer(self):
        with self.assertRaises(ValueError):
            self.preview()
        self.assertFalse(self.path.exists())
        self.accept_note()
        invoice=self.preview()
        self.assertEqual(invoice["gross_cents"],20000)
        self.assertEqual(invoice["payment_days"],30)
        self.assertEqual(invoice["due_date"],(self.now.date()+timedelta(days=30)).isoformat())
        self.assertEqual(invoice["mode"],"SIMULATION_ONLY")
        for flag in ("buyer_accepted","invoice_issued","invoice_eligible","real_receivable",
                     "payment_received","revenue_realized","funds_available","external_authority"):
            self.assertIs(invoice[flag],False)
        self.assertFalse(self.path.exists())

    def test_create_idempotent_and_exact_plan_history(self):
        self.accept_note()
        invoice=self.preview()
        self.assertIsNone(self.guard.simulated_invoice_action("find",self.plan))
        record=self.create(invoice)
        self.assertEqual(record,self.create(invoice))
        self.assertEqual(record,self.history(record))
        self.assertEqual(record,self.guard.simulated_invoice_action("find",self.plan))
        self.assertEqual(record["simulated_outstanding_cents"],20000)
        self.assertEqual(record["state"],"SIMULATED_UNPAID")
        with self.assertRaises(ValueError):
            self.guard.simulated_invoice_action("history","0"*64,invoice_id=invoice["invoice_id"])

    def test_runtime_history_uses_read_only_finance_stores(self):
        from nexus_exchange.operator_history_read import open_history
        self.accept_note()
        record=self.create()
        before=self.path.read_bytes()
        obligations=self.fixture.directory/"operator-obligations.sqlite3"
        obligation_bytes=obligations.read_bytes()
        with patch("nexus_exchange.operator_history_read.open_history", wraps=open_history) as opened:
            self.assertEqual(self.history(record),record)
            self.assertEqual(self.guard.simulated_invoice_action("find",self.plan),record)
            self.assertEqual(self.guard.csv_obligation_action("history",self.plan,
                obligation_id=self.obligation["obligation_id"]),self.obligation)
            self.preview()
        self.assertEqual({call.kwargs["table"] for call in opened.call_args_list},
                         {"sim_invoices_v1","csv_obligations_v1"})
        self.assertEqual(self.path.read_bytes(),before)
        self.assertEqual(obligations.read_bytes(),obligation_bytes)

    def test_finance_store_read_only_rejects_mutation_transactions(self):
        from nexus_exchange.deliverable_obligations import ObligationStore
        self.accept_note()
        record=self.create()
        obligations=self.fixture.directory/"operator-obligations.sqlite3"
        for cls,path in ((InvoiceStore,self.path),(ObligationStore,obligations)):
            with self.subTest(store=cls.__name__):
                before=path.read_bytes()
                with self.assertRaises(ValueError):
                    cls(path,read_only=True)
                with cls(path,existing_only=True,read_only=True) as store:
                    with self.assertRaises(PermissionError):
                        with store._transaction(write=True,halted=False,halt_check=None):
                            self.fail("read-only mutation admitted")
                self.assertEqual(path.read_bytes(),before)
        self.assertEqual(self.history(record),record)

    def test_exact_partial_and_settled_balances(self):
        self.accept_note()
        record=self.create()
        partial=self.payment(record,"75.13")
        self.assertEqual(partial["simulated_received_cents"],7513)
        self.assertEqual(partial["simulated_outstanding_cents"],12487)
        self.assertEqual(partial["state"],"SIMULATED_PARTIAL")
        final=self.payment(partial,"124.87","SIM-SECOND")
        self.assertEqual(final["simulated_received_cents"],20000)
        self.assertEqual(final["simulated_outstanding_cents"],0)
        self.assertEqual(final["state"],"SIMULATED_SETTLED")
        self.assertFalse(final["payment_received"])
        self.assertFalse(final["revenue_realized"])
        self.assertEqual(self.history(final),final)

    def test_duplicate_overpayment_stale_head_and_settled_reject(self):
        self.accept_note()
        record=self.create()
        partial=self.payment(record)
        for args in (dict(record=partial,ref="SIM-FIRST"),dict(record=partial,amount="150.01",ref="SIM-OVER"),
                     dict(record=record,ref="SIM-STALE")):
            with self.assertRaises(ValueError):
                self.payment(**args)
        self.assertEqual(self.history(record),partial)
        final=self.payment(partial,"150","SIM-SECOND")
        with self.assertRaises(ValueError):
            self.payment(final,"0.01","SIM-EXTRA")
        self.assertEqual(self.history(final),final)

    def test_changed_obligation_holds_new_simulation_and_receipts(self):
        self.accept_note()
        invoice=self.preview()
        record=self.create(invoice)
        self.fixture.evidence.write_bytes(b"synthetic revised requirements")
        self.fixture.note(self.obligation,kind="revision_request_noted")
        with self.assertRaises(ValueError):
            self.preview()
        with self.assertRaises(ValueError):
            self.payment(record)
        self.assertEqual(self.history(record),record)

    def test_confirmed_preview_identity_and_one_invoice_per_plan(self):
        self.accept_note()
        invoice=self.preview()
        for changes in (dict(confirmed=1),dict(expected_invoice_id="0"*64)):
            with self.assertRaises((ValueError,PermissionError)):
                self.create(invoice,**changes)
        self.assertFalse(self.path.exists())
        self.create(invoice)
        alternate=self.preview(issue_date=(self.now.date()+timedelta(days=1)).isoformat())
        with self.assertRaises(ValueError):
            self.create(alternate)

    def test_amount_date_and_reference_validation(self):
        self.accept_note()
        record=self.create()
        for amount in ("0","-1","0.001","1e2",True,"1000000000000"):
            with self.assertRaises(ValueError):
                self.payment(record,amount)
        for ref in ("REAL-123","SIM-","SIM-secret@email","SIM-lower"):
            with self.assertRaises(ValueError):
                self.payment(record,ref=ref)
        with self.assertRaises(ValueError):
            self.payment(record,paid_on=(self.now.date()-timedelta(days=1)).isoformat())
        with self.assertRaises(ValueError):
            self.preview(issue_date="2026-02-30")
        self.assertEqual(self.history(record),record)

    def test_historical_simulation_does_not_reinstate_current_eligibility(self):
        self.accept_note()
        with ProfileStore(self.fixture.directory/"owner-profile.sqlite3") as store:
            store.save(profile(hours_per_week=30),halted=False)
        record=self.create()
        self.assertTrue(record["historical_only"])
        self.assertFalse(record["execution_eligible"])
        self.assertFalse(record["zero_capital_verified"])

    def test_reconciliation_integrity_and_rollback_on_halt(self):
        self.accept_note()
        record=self.create()
        with InvoiceStore(self.path,existing_only=True) as store:
            states=iter([False,False,True])
            with self.assertRaises(PermissionError):
                store.payment(self.plan,record["invoice"]["invoice_id"],expected_head=record["head_sha256"],
                    sim_reference="SIM-ROLLBACK",amount="1",paid_on=self.issue,now=self.now,
                    confirmed=True,halted=False,halt_check=lambda:next(states,True))
        self.assertEqual(self.history(record),record)
        self.payment(record)
        with InvoiceStore(self.path,existing_only=True) as store:
            store.db.execute("UPDATE sim_receipts_v1 SET payload='{}'")
        with self.assertRaises(ValueError):
            self.history(record)

    def test_synthetic_reference_unique_across_invoice_records(self):
        self.accept_note()
        invoice=self.preview()
        # Store-level fixture for an independent alternative plan; no real
        # customer data. Recompute the synthetic invoice identity only.
        from nexus_exchange.lead_store import _digest,_json
        alternate=dict(invoice,plan_id="1"*64,obligation_id="2"*64)
        alternate["invoice_id"]=_digest(_json({k:v for k,v in alternate.items() if k!="invoice_id"}))
        with InvoiceStore(":memory:") as store:
            a=store.create(invoice,now=self.now,confirmed=True,halted=False)
            b=store.create(alternate,now=self.now,confirmed=True,halted=False)
            for i,row in enumerate((a,b)):
                args=dict(expected_head=row["head_sha256"],sim_reference="SIM-GLOBAL",amount="1",
                          paid_on=self.issue,now=self.now,confirmed=True,halted=False)
                key=row["invoice"]["invoice_id"]
                plan=row["invoice"]["plan_id"]
                if i==0:
                    store.payment(plan,key,**args)
                else:
                    with self.assertRaises(ValueError):
                        store.payment(plan,key,**args)

    def test_suppressed_receipt_never_reports_success(self):
        self.accept_note()
        original=self.create()
        with InvoiceStore(self.path,existing_only=True) as store:
            store.db.execute("CREATE TRIGGER suppressed BEFORE INSERT ON sim_receipts_v1 "
                             "BEGIN SELECT RAISE(IGNORE); END")
            with self.assertRaisesRegex(ValueError,"trigger"):
                self.payment(original)
            # Independently exercise the publication check on the same connection,
            # even if the preventative guard is unavailable. Synthetic test only.
            with patch.object(store,"_guard_write",return_value=None):
                with self.assertRaisesRegex(ValueError,"publication mismatch"):
                    store.payment(self.plan,original["invoice"]["invoice_id"],
                        expected_head=original["head_sha256"],sim_reference="SIM-FIRST",
                        amount="50.00",paid_on=self.issue,now=self.now,confirmed=True,halted=False)
            self.assertFalse(store.db.in_transaction)
            self.assertEqual(self.history(original),original)
            store.db.execute("DROP TRIGGER suppressed")
        self.assertEqual(self.payment(original)["simulated_received_cents"],5000)

    def test_temporary_shadow_and_trigger_do_not_capture_receipts(self):
        self.accept_note()
        original=self.create()
        with InvoiceStore(self.path,existing_only=True) as store:
            args=dict(expected_head=original["head_sha256"],sim_reference="SIM-TEMP",
                      amount="1",paid_on=self.issue,now=self.now,confirmed=True,halted=False)
            key=original["invoice"]["invoice_id"]
            store.db.execute("CREATE TEMP TABLE sim_receipts_v1 AS SELECT * FROM main.sim_receipts_v1")
            self.assertEqual(store.history(self.plan,key,now=self.now,halted=False),original)
            with self.assertRaisesRegex(ValueError,"shadow"):
                store.payment(self.plan,key,**args)
            store.db.execute("DROP TABLE temp.sim_receipts_v1")
            store.db.execute("CREATE TEMP TRIGGER suppressed BEFORE INSERT ON main.sim_receipts_v1 "
                             "BEGIN SELECT RAISE(IGNORE); END")
            with self.assertRaisesRegex(ValueError,"trigger"):
                store.payment(self.plan,key,**args)
            store.db.execute("DROP TRIGGER temp.suppressed")
            self.assertEqual(store.history(self.plan,key,now=self.now,halted=False),original)
            self.assertEqual(store.payment(self.plan,key,**args)["simulated_received_cents"],100)

    def test_halt_unknown_action_and_capacity(self):
        self.accept_note()
        record=self.create()
        with patch("nexus_exchange.simulated_receivables.MAX_RECEIPTS",0):
            with self.assertRaises(ValueError):
                self.payment(record)
        with self.assertRaises(ValueError):
            self.guard.simulated_invoice_action("send",self.plan)
        self.guard.set()
        with self.assertRaises(PermissionError):
            self.history(record)
        with self.assertRaises(PermissionError):
            self.payment(record)



    def test_duplicate_invoice_identity_in_damaged_archive(self):
        import sqlite3
        self.accept_note()
        original=self.create()
        key=original["invoice"]["invoice_id"]
        # Owned fixture: intentionally omit unique constraints.
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript("CREATE TABLE copied AS SELECT * FROM sim_invoices_v1;"
                             "INSERT INTO copied SELECT * FROM sim_invoices_v1;"
                             "DROP TABLE sim_invoices_v1;"
                             "ALTER TABLE copied RENAME TO sim_invoices_v1;")
        with InvoiceStore(self.path,existing_only=True,read_only=True) as store:
            with self.assertRaisesRegex(ValueError,"ambiguous"):
                store.history(self.plan,key,now=self.now,halted=False)
            with self.assertRaisesRegex(ValueError,"ambiguous"):
                store.find(self.plan,now=self.now,halted=False)
        with InvoiceStore(self.path,existing_only=True) as store:
            with self.assertRaisesRegex(ValueError,"ambiguous"):
                store.create(original["invoice"],now=self.now,confirmed=True,halted=False)
        # A distinct invoice ID for the same plan must not make the original
        # individually selectable. This is a corruption fixture, not a valid invoice.
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE sim_invoices_v1 SET invoice_id=? WHERE rowid=(SELECT MAX(rowid) FROM sim_invoices_v1)",("0"*64,))
        with InvoiceStore(self.path,existing_only=True,read_only=True) as store:
            with self.assertRaisesRegex(ValueError,"ambiguous"):
                store.history(self.plan,key,now=self.now,halted=False)

if __name__=="__main__":
    unittest.main()
