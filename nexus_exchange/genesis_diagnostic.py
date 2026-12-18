"""Owned, offline Genesis lifecycle diagnostic.

Only fixed synthetic fixtures in a fresh temporary directory. No user data,
external transport, customer, contract, real invoice, or real payment.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from . import sam_search
from .advisory_attempts import AdvisoryAttemptStore, DB_NAME as ADVISORY_DB
from .advisory_fixture_transcript import FIXTURE_MODEL_SHA256
from .cash_feasibility import COSTS
from .council_workspace import validate_advisory_completion
from .correspondence_thread import _FLAGS as THREAD_FLAGS
from .database_backup import create_backup, restore_backup, verify_backup
from .checklist_store import context_for
from .csv_workspace import CsvWorkspace
from .deliverable_files import preview_pins
from .finance_workspace import FinanceWorkspace
from .evidence import fingerprint
from .lead_store import _digest, _json
from .obligation_workspace import ObligationWorkspace
from .operator_capabilities import CSV_ID, assess_requirements
from .owner_profile import ProfileStore
from .review_ranking import RankingStore
from .ranking_workspace import RankingWorkspace
from .service_handoff import review_scope
from .runtime_guard import RuntimeGuard
from .scenario_evidence import ScenarioEvidenceStore, ASSUMPTION_FIELDS

FORMAT="nexus-owned-genesis-diagnostic-v2"
_START=datetime(2026,11,24,12,tzinfo=timezone.utc)
_RAW=b"name,id,category\nBeta,002,Research\nAlpha,001,Design\n"
_EXPECTED=b'"id","name","category"\r\n"001","Alpha","Design"\r\n"002","Beta","Research"\r\n'
_TITLE="Owned synthetic CSV sorting work sample"
_FLAGS=("model_executed","actual_opportunity_verified","requirements_verified","buyer_accepted",
        "contract_awarded","invoice_issued","payment_received","revenue_realized",
        "funds_available","zero_capital_verified","independently_verified",
        "execution_eligible","external_authority","reinvestment_authorized",
        "commercial_dispatch_enabled","release_eligible")


def _check(condition,code):
    if not condition:
        raise RuntimeError("GENESIS_DIAGNOSTIC_"+code)


def selected_context(store, first, profile, now, halted):
    lead = store._current(first["context"], profile, now, halted)
    ctx = context_for(lead)
    _check(ctx == first["context"] == first["operator_capability"]["context"]
        and all(lead[key] == first[key] for key in ("title", "notice_id", "source", "source_url")),
        "RANKED_CONTEXT")
    return ctx


def _denied(operation,exception):
    try:
        operation()
    except exception:
        return
    raise RuntimeError("GENESIS_DIAGNOSTIC_NEGATIVE_CONTROL_FAILED")


def _false(record,keys):
    _check(all(record.get(k) is False for k in keys),"AUTHORITY")


def _advisory_review(guard, plan_id, snapshot, now, pass_check):
    """Exercise the same consent and collection path as the synthetic desktop review."""
    try:
        refused=guard.prepare_advisory_process(plan_id)
        _denied(lambda:guard.start_prepared_advisory_process(
            plan_id,refused["preview_id"],confirmed=False),PermissionError)
        _denied(lambda:guard.start_prepared_advisory_process(
            plan_id,refused["preview_id"],confirmed=True),PermissionError)
        preview=guard.prepare_advisory_process(plan_id)
        _false(preview,("external_authority","dispatch_enabled"))
        pass_check("ADVISORY_CONSENT_REQUIRED",preview["synthetic_only"] is True
                   and preview["next_attempt"]==1 and preview["plan_id"]==plan_id
                   and preview["snapshot_sha256"]==snapshot["snapshot_sha256"]
                   and preview["preview_id"]!=refused["preview_id"])
        ticket=guard.start_prepared_advisory_process(plan_id,preview["preview_id"],confirmed=True)
        _check(guard.advisory_process_pending() and guard.status()["advisory_cleanup_unconfirmed"]
               and ticket["attempt"]==1 and ticket["plan_id"]==plan_id,"ADVISORY_RESERVATION")
        # Advance only the synthetic clock. A replay of the launch snapshot
        # must differ from an inspection made after the supervisor joins.
        now[0]+=timedelta(seconds=1)
        deadline=monotonic()+20
        while True:
            result=guard.poll_advisory_process()
            if result is not None:
                break
            _check(monotonic()<deadline,"ADVISORY_TIMEOUT")
            sleep(0.01)
    finally:
        if guard.advisory_process_pending():
            guard.set()
            guard.drain_advisory_process()
    validate_advisory_completion(result,ticket)
    current=guard.council_action("inspect",plan_id)
    row=result["attempts"][0]
    review=result["review"]
    pass_check("ADVISORY_FRESH_REVIEW",not guard.status()["advisory_cleanup_unconfirmed"]
               and row["model_sha256"]==FIXTURE_MODEL_SHA256
               and row["snapshot_sha256"]==preview["snapshot_sha256"]
               and row["snapshot_sha256"]!=current["snapshot_sha256"]
               and review["current_snapshot_sha256"]==current["snapshot_sha256"]
               and review["current_evaluated_at"]==current["evaluated_at"]
               and {item["field"] for item in review["advice"]}==set(ASSUMPTION_FIELDS)
               and all(item["reason"]=="REFERENCES_REQUIRE_VERIFICATION"
                       for item in review["advice"]))
    return {key:value for key,value in result.items() if key!="review"}


def _check_recipient_file(guard, plan_id, scope, candidate, path, *, matches):
    """Exercise the read-only comparison using only explicitly selected fixture files."""
    result = guard.operator_action("recipient_evidence", plan_id, **scope,
                                   evidence_path=path, confirmed=True)
    _false(result, ("recipient_verified", "independently_verified", "contact_permission_verified",
                    "execution_eligible", "send_enabled", "external_authority"))
    _check(result["historical_only"] is True
           and result["draft_id"] == scope["draft_id"]
           and result["recipient_id"] == scope["recipient_id"]
           and result["expected_reference"] == candidate["evidence_reference"]
           and result["observed_reference"] == fingerprint(path, halted=guard.is_set())
           and result["byte_match"] is matches
           and result["status"] == ("BYTE_MATCH" if matches else "BYTE_MISMATCH"),
           "RECIPIENT_EVIDENCE")


def _exercise_restored_review(guard, epoch, subject, phrase, plan_id, draft, candidate, evidence, reply, thread):
    """Exercise the private owner path only on an already provisioned synthetic restore."""
    from .operator_recipients import render_correspondence
    from .correspondence_workspace import preview_followup_snapshot
    from .diplomat_followup import render_followup

    ids = dict(plan_id=plan_id, draft_id=draft["draft_id"], recipient_id=candidate["recipient_id"])
    selected = dict(**ids, evidence_path=evidence, selected=True)
    expected = (render_correspondence(draft, candidate, halted=guard.is_set())
                + "\n\nSelected file matches the saved evidence bytes.\n"
                + candidate["evidence_reference"]
                + "\nRecipient identity and permission to contact remain unverified.")

    def historical(record):
        _false(record, ("recipient_verified", "contact_permission_verified", "independently_verified",
                        "execution_eligible", "send_enabled", "dispatch_enabled", "external_authority"))
        _check(record["byte_match"] is True and record["historical_only"] is True, "OWNER_HISTORY")

    def login():
        session = guard._start_owner_review_with_passphrase(subject, phrase)
        _false(session, ("external_authority", "dispatch_enabled"))
        _check(session["local_review_session"] is True, "OWNER_SESSION")

    def preview():
        login()
        record = guard._prepare_evidence_rfq_review(**selected)
        historical(record)
        _check(record["text"] == expected, "OWNER_PREVIEW")
        return record["token"]

    def confirm(token):
        return guard._confirm_evidence_rfq_review(token, **selected, confirmed=True)

    _denied(lambda: guard._prepare_evidence_rfq_review(**selected), PermissionError)
    token = preview()
    result = confirm(token)
    historical(result)
    _check(result["review_matched"] is True, "OWNER_MATCH")
    _denied(lambda: confirm(token), PermissionError)
    _check(guard._owner_review is None, "OWNER_REPLAY")

    # Compare the restored view with the original pre-backup reply and draft.
    followup = preview_followup_snapshot(draft, candidate, thread)
    followup_ids = dict(**ids, expected_head=thread["head_sha256"],
                        reply_event_sha256=thread["events"][0]["event_sha256"],
                        evidence_path=reply, selected=True)
    login()
    shown = guard._prepare_followup_review(**followup_ids)
    historical(shown)
    followup_flags = ("reply_authenticated", "delivery_verified", "commitment_enabled")
    _false(shown, followup_flags)
    _check(shown["text"] == render_followup(followup), "OWNER_FOLLOWUP_PREVIEW")
    matched = guard._confirm_followup_review(shown["token"], **followup_ids, confirmed=True)
    historical(matched)
    _false(matched, followup_flags)
    _check(matched["review_matched"] is True, "OWNER_FOLLOWUP_MATCH")
    _denied(lambda: guard._confirm_followup_review(shown["token"], **followup_ids, confirmed=True),
            PermissionError)
    _check(guard._owner_review is None, "OWNER_FOLLOWUP_REPLAY")

    unconfirmed = preview()
    _denied(lambda: guard._confirm_evidence_rfq_review(unconfirmed, **selected), PermissionError)
    _check(guard._owner_review is None, "OWNER_CONFIRMATION")
    _denied(lambda: confirm(unconfirmed), PermissionError)

    login()
    _denied(lambda: guard._prepare_evidence_rfq_review(
        **ids, evidence_path=reply, selected=True), PermissionError)
    _check(guard._owner_review is None, "OWNER_WRONG_EVIDENCE")

    interrupted = preview()
    guard.set()
    _check(guard.is_set(), "OWNER_HALT")
    _denied(lambda: confirm(interrupted), PermissionError)
    guard.resume()
    _denied(lambda: confirm(interrupted), PermissionError)
    _check(guard._owner_review is None, "OWNER_RESUMED")
    revoked = preview()
    epoch.change(subject, expected=2, enabled=False)
    _denied(lambda: confirm(revoked), PermissionError)
    _check(guard._owner_review is None and epoch.current(subject) == (3, False), "OWNER_REVOKED")
    return result["review_matched"]


def run_desktop_diagnostic(*, confirmed=None):
    """Require the extra restored-owner exercise before returning the portable v2 proof."""
    report, reviewed = _run_diagnostic(confirmed=confirmed, desktop=True)
    _check(reviewed is True, "OWNER_DRILL")
    return report


def run_diagnostic(*,confirmed=None):
    """Run only the portable lifecycle without creating synthetic owner credentials."""
    report, _ = _run_diagnostic(confirmed=confirmed, desktop=False)
    return report


def _run_diagnostic(*, confirmed, desktop):
    """Run the fixed local lifecycle, then delete all synthetic working files.

    Confirmation is exclusively for this owned temporary simulation.
    No path, external URL, callback, credential, amount or user profile input.
    """
    if confirmed is not True:
        raise PermissionError("explicit owned Genesis diagnostic confirmation required")
    # A controlled fixture clock models the timeline and avoids using the
    # host date as a commercial fact. It advances, including across restart.
    now=[_START]
    clock=lambda:now[0]
    issue=(_START+timedelta(days=18)).date()
    due=issue+timedelta(days=30)
    first_day=issue+timedelta(days=10)
    final_day=due+timedelta(days=5)
    counts={"fixture_transport_calls":0,"external_requests":0}
    reviewed_owner = None
    checks=[]
    def pass_check(name,condition=True):
        _check(condition,name)
        checks.append(name)
    def transport(params,key):
        counts["fixture_transport_calls"]+=1
        _check(counts["fixture_transport_calls"]==1 and params["offset"]==0
               and params["title"]=="csv sorting" and key=="owned-fixture-only","TRANSPORT_SCOPE")
        base=dict(type="Combined Synopsis/Solicitation",active="Yes",postedDate="2026-11-20",
                  responseDeadLine=(_START+timedelta(days=7)).isoformat(),naicsCode="541519")
        rows=[dict(base,noticeId="1"*32,title="Owned synthetic general IT services"),
              dict(base,noticeId="2"*32,title=_TITLE),
              dict(base,noticeId="3"*32,title="Owned synthetic CSV normalization",active="No")]
        return 200,_json(dict(totalRecords=len(rows),limit=sam_search.PAGE_SIZE,
                              offset=0,opportunitiesData=rows)).encode("ascii")

    profile=dict(mode="genesis",budget="0.00",hours_per_week=20,sources=["sam"],
                 naics=["541519"],cpv=[],keywords=["csv sorting"])
    scenario=dict(currency="USD",compensation="200.00",probability_delivery_bps=8000,
        probability_payment_given_delivery_bps=7500,delivery_days=7,
        payment_days_after_delivery=30,labor_hours=10,costs=dict.fromkeys(COSTS,"0.00"))
    timing=dict(preparation_days=2,preparation_hours=4,
        delivery_start=(_START+timedelta(days=11)).isoformat(),
        delivery_deadline=(_START+timedelta(days=18)).isoformat())
    spec=dict(input_sha256=sha256(_RAW).hexdigest(),columns=["id","name","category"],
              key_column="id",expected_rows=2)

    with TemporaryDirectory(prefix="nexus-genesis-owned-") as scratch:
        root=Path(scratch).resolve()
        directory=root/"original"
        directory.mkdir()
        source=directory/"owned-input.csv"
        output=directory/"owned-output.csv"
        source.write_bytes(_RAW)
        evidence=directory/"owned-assumption-reference.txt"
        evidence.write_bytes(b"Owned synthetic assumption reference; not factual evidence.")
        acceptance=directory/"owned-acceptance-claim.txt"
        acceptance.write_bytes(b"Owned synthetic acceptance claim; no customer or real award.")
        with RuntimeGuard(directory,clock=clock) as guard:
            pass_check("STARTUP_HALTED",guard.is_set())
            guard.resume()
            report=sam_search.search(sam_search.Query(_START.date()-timedelta(days=7),
                _START.date(),"csv sorting"),"owned-fixture-only",
                approved=True,halt_check=guard.is_set,transport=transport,clock=clock)
            pass_check("FIXTURE_DISCOVERY",report["returned"]==3 and report["requests"]==1
                       and not report["truncated"])
            _check(all(row["execution_eligible"] is False and row["external_authority"] is False
                       for row in report["leads"]),"DISCOVERY_AUTHORITY")
            with ProfileStore(directory/"owner-profile.sqlite3") as store:
                store.save(profile,halted=guard.is_set())
            with RankingStore(directory/"scout-leads.sqlite3") as store:
                pass_check("ARCHIVE_IDEMPOTENT",store.record(report,now=clock(),halted=guard.is_set())==3
                    and store.record(report,now=clock(),halted=guard.is_set())==0)
                ranking=store.rank_review(profile=profile,now=clock(),operator_focus=True,
                                          halted=guard.is_set())
                first=ranking["rows"][0]
                pass_check("CAPABILITY_FOCUS",first["title"]==_TITLE
                    and first["operator_capability"]["state"]=="IMPLEMENTED_TITLE_HINT_ONLY"
                    and ranking["implemented_hint_count"]==1
                    and ranking["rows"][-1]["review_tier"]=="SOURCE_REVIEW_REQUIRED")
                # Resolve the actual ranked immutable context, never a title match.
                ctx=selected_context(store,first,profile,clock(),guard.is_set())
                plan_id=store.save(ctx,scenario,timing,profile=profile,now=clock(),halted=guard.is_set())
                model=store.evaluate(plan_id,profile=profile,now=clock(),halted=guard.is_set())
                pass_check("ZERO_EXPOSURE_MODEL",model["cash"]["modeled_cash_exposure"]==Decimal("0")
                    and model["cash"]["modeled_expected_net"]==Decimal("120")
                    and model["cash"]["modeled_budget_fit"] is True
                    and model["schedule"]["modeled_schedule_fit"] is True
                    and model["genesis_verified"] is False)
            requirements=dict(capability_id=CSV_ID,input_format="UTF8_CSV",
                input_bytes=len(_RAW),max_cell_chars=8,preserve_all_fields=True,
                requires_deduplication=False,requires_inference=False,requires_formulas=False,
                specification=spec)
            declared=assess_requirements(requirements,halted=guard.is_set())
            pass_check("DECLARED_STRUCTURE_ONLY",declared["declared_structure_fits"] is True
                and declared["requirements_verified"] is False and declared["source_bytes_checked"] is False)
            guard.council_action("register",plan_id)
            missing=guard.council_action("run_once",plan_id)
            pass_check("COUNCIL_MISSING_EVIDENCE",missing["review"]["status"]=="NEEDS_EVIDENCE"
                and missing["ledger"]["attempts_used"]==1)
            now[0]+=(timedelta(seconds=1))
            with ScenarioEvidenceStore(directory/"scout-leads.sqlite3") as store:
                for field in ASSUMPTION_FIELDS:
                    store.attach(plan_id,field,evidence,profile=profile,now=clock(),
                                 halted=guard.is_set(),halt_check=guard.is_set)
            reviewed=guard.council_action("run_once",plan_id)
            pass_check("COUNCIL_REVIEW_ONLY",reviewed["review"]["status"]=="ADVANCE_REVIEW_ONLY"
                and reviewed["ledger"]["attempts_used"]==2
                and reviewed["snapshot"]["referenced"]==len(ASSUMPTION_FIELDS)
                and reviewed["snapshot"]["independently_verified_count"]==0)
            _false(reviewed,("commercial_facts_verified","execution_eligible","external_authority","release_eligible"))
            _denied(lambda:guard.council_action("run_once",plan_id),PermissionError)
            pass_check("COUNCIL_TERMINAL_NO_REPLAY")
            advisory=_advisory_review(guard,plan_id,reviewed["snapshot"],now,pass_check)

            # Exercise exact draft -> recipient -> local evidence thread before
            # the fixture opportunity expires. No contact source is fetched.
            supplier=dict(scheme="REGISTRY",identifier="OWNED-SUPPLIER",name="Owned synthetic supplier",
                roles=["supplier"],classifications=[dict(scheme="NAICS",code="541519")],
                regions=["US-CA"],currency="USD",capacity="1000.00",
                source_url="https://example.org/synthetic",observed_at=clock().isoformat())
            rfq=guard.operator_action("save",plan_id,supplier=supplier,region="US-CA",
                items=[dict(description="Owned CSV work sample",quantity="1",unit="job",
                            classification=dict(scheme="NAICS",code="541519"))])
            draft_id=rfq["draft"]["draft_id"]
            recipient=dict(scheme="REGISTRY",identifier="OWNED-SUPPLIER",
                organization_name="Owned synthetic supplier",email="quotes@example.org",
                source_url="https://example.org/contact",observed_at=clock().isoformat())
            declaration=dict(draft_id=draft_id,supplier=supplier,recipient=recipient,evidence_path=evidence)
            candidate=guard.operator_action("recipient_preview",plan_id,**declaration)
            saved=guard.operator_action("recipient_save",plan_id,**declaration,
                expected_recipient_id=candidate["recipient_id"],confirmed=True)
            scope=dict(draft_id=draft_id,recipient_id=candidate["recipient_id"])
            _check_recipient_file(guard, plan_id, scope, candidate, evidence, matches=True)
            pass_check("CORRESPONDENCE_SCOPE_PINNED",saved["candidate"]==candidate
                and candidate["scope"]["draft_id"]==draft_id
                and guard.operator_action("thread_history",plan_id,**scope) is None)
            _denied(lambda:guard.operator_action("thread_open",plan_id,**scope,
                supplier=supplier,confirmed=False),PermissionError)
            opened=guard.operator_action("thread_open",plan_id,**scope,supplier=supplier,confirmed=True)
            now[0]+=timedelta(seconds=1)
            reply=directory/"owned-simulated-reply.txt"
            reply.write_bytes(b"Owned simulated reply; no external transmission.")
            event=dict(**scope,supplier=supplier,kind="SIMULATED_REPLY",evidence_path=reply,
                expected_head=opened["head_sha256"],expected_evidence=fingerprint(reply,halted=False),
                confirmed=True)
            thread=guard.operator_action("thread_append",plan_id,**event)
            _denied(lambda:guard.operator_action("thread_append",plan_id,**event),ValueError)
            _denied(lambda:guard.operator_action("thread_history",plan_id,
                draft_id=draft_id,recipient_id="0"*64),ValueError)
            _false(thread,("external_authority","send_enabled","recipient_verified",
                           "reply_authenticated","delivery_verified","commitment_enabled"))
            pass_check("CORRESPONDENCE_REPLAY_DENIED",len(thread["events"])==1
                and guard.operator_action("thread_history",plan_id,**scope)==thread)

            csv=CsvWorkspace(plan_id,action=guard.csv_file_action,blocked_check=guard.is_set)
            preview=csv.preview(source,"id,name,category","id","2")
            pass_check("ARTIFACT_EXACT_QA",preview["artifact"]==_EXPECTED
                and preview["report"]["local_criteria_passed"] is True
                and preview["report"]["input_sha256"]==spec["input_sha256"])
            now[0]+=timedelta(seconds=1)
            csv.export(output,confirmed=True)
            pass_check("ACTUAL_LOCAL_ARTIFACT",output.read_bytes()==_EXPECTED)
            csv.preview(source,"id,name,category","id","2")
            _denied(lambda:csv.export(output,confirmed=True),ValueError)
            pass_check("NO_OVERWRITE",output.read_bytes()==_EXPECTED)
            service_review=RankingWorkspace(directory,halt_check=guard.is_set,clock=clock).review_requirements(ctx,requirements)
            service_scope=review_scope(service_review)
            scoped_args=dict(context=ctx,requirements=requirements,expected_scope=service_scope,
                             source_path=source,right_source_path=None,confirmed=True)
            scoped=guard.preview_scoped_service_files(plan_id,**scoped_args)
            pass_check("SCOPED_REVIEW_BOUND",scoped["review_scope_sha256"]==service_scope
                and scoped["sample"]==preview and scoped["external_authority"] is False)
            scoped_pins=preview_pins(scoped["sample"])
            scoped_output=directory/"owned-scoped-output.csv"
            # Negative controls exercise the real export boundary before any file is published.
            denied_output=directory/"owned-denied-output.csv"
            wrong_pins=dict(scoped_pins,expected_artifact="0"*64)
            _denied(lambda:guard.export_scoped_service_files(plan_id,**scoped_args,
                destination_path=denied_output,expected_pins=wrong_pins),ValueError)
            _check(not denied_output.exists(),"SCOPED_CHANGED_PIN_NO_OUTPUT")
            _denied(lambda:guard.export_scoped_service_files(plan_id,
                **dict(scoped_args,confirmed=False),destination_path=denied_output,
                expected_pins=scoped_pins),PermissionError)
            _check(not denied_output.exists(),"SCOPED_UNCONFIRMED_NO_OUTPUT")
            receipt=guard.export_scoped_service_files(plan_id,**scoped_args,
                destination_path=scoped_output,expected_pins=scoped_pins)
            pass_check("SCOPED_LOCAL_EXPORT",receipt["review_scope_sha256"]==service_scope
                and receipt["exported"] is True and scoped_output.read_bytes()==_EXPECTED)
            obligation=guard.register_scoped_service_files(plan_id,**scoped_args,
                artifact_path=scoped_output,expected_pins=scoped_pins)
            provenance=obligation["scout_review"]
            pass_check("SCOPED_OBLIGATION_PROVENANCE",provenance["review_scope_sha256"]==service_scope
                and provenance["review"]["requirements_assessment"]["declared_input"]["specification"]==spec
                and guard.register_scoped_service_files(plan_id,**scoped_args,
                    artifact_path=scoped_output,expected_pins=scoped_pins)==obligation)
            pass_check("OBLIGATION_BOUND",obligation["binding"]["qa_report"]==preview["report"]
                and obligation["buyer_accepted"] is False)
            # Advance the fixture clock to the modeled delivery date. No
            # attempt is made to re-open the stale procurement opportunity.
            now[0]=_START+timedelta(days=18)
            ledger=ObligationWorkspace(plan_id,action=guard.csv_obligation_action,blocked_check=guard.is_set)
            ledger.inspect(obligation["obligation_id"])
            obligation=ledger.note("acceptance_claim_noted",acceptance,confirmed=True)
            pass_check("UNVERIFIED_ACCEPTANCE_NOTE",len(obligation["notes"])==1
                and obligation["buyer_accepted"] is False and obligation["invoice_eligible"] is False)
            finance=FinanceWorkspace(obligation,action=guard.simulated_invoice_action,blocked_check=guard.is_set)
            invoice=finance.preview(issue.isoformat())
            pass_check("INVOICE_TERMS_PINNED",invoice["gross_cents"]==20000 and invoice["due_date"]==due.isoformat()
                and invoice["obligation_head_sha256"]==obligation["head_sha256"])
            finance.create(confirmed=True)
            now[0]+=timedelta(days=10)
            partial=finance.payment("SIM-OWNEDFIRST","75.13",first_day.isoformat(),confirmed=True)
            pass_check("PARTIAL_RECONCILIATION",partial["simulated_received_cents"]==7513
                and partial["simulated_outstanding_cents"]==12487 and partial["payment_received"] is False)
            _denied(lambda:finance.payment("SIM-OWNEDFIRST","1",first_day.isoformat(),confirmed=True),ValueError)
            finance.refresh()
            _denied(lambda:finance.payment("SIM-OWNEDOVER","124.88",first_day.isoformat(),confirmed=True),ValueError)
            pass_check("DUPLICATE_AND_OVERPAYMENT_DENIED",finance.refresh()==partial)
            held=finance.cashflow(first_day.isoformat(),"2500")
            pass_check("PARTIAL_ALLOCATION_HELD",held["allocation_modeled"] is False)
            guard.set()
            _denied(lambda:guard.simulated_invoice_action("find",plan_id),PermissionError)
            pass_check("EMERGENCY_HALT_DENIES")

        backup=root/"backup"
        restored=root/"restored"
        manifest=create_backup(directory,backup,confirmed=True)
        # Exercise recovery rejection on a separate owned copy, leaving the
        # original snapshot available for the positive restore below.
        damaged=copytree(backup,root/"damaged-backup")
        with (damaged/"events.sqlite3").open("ab") as handle:
            handle.write(b"owned-diagnostic-corruption")
        rejected=root/"rejected-restore"
        _denied(lambda:verify_backup(damaged),ValueError)
        _denied(lambda:restore_backup(damaged,rejected,confirmed=True),ValueError)
        _check(not rejected.exists(),"DAMAGED_RESTORE_NO_OUTPUT")
        _check(verify_backup(backup)==manifest,"ORIGINAL_BACKUP_UNCHANGED")
        recovery=restore_backup(backup,restored,confirmed=True)
        pass_check("CORRESPONDENCE_BACKUP_INVENTORY",
            {"operator.sqlite3","operator-recipients.sqlite3","operator-threads.sqlite3"}
                <= {row["name"] for row in manifest["files"]}
            and not (restored/reply.name).exists()
            and not (restored/evidence.name).exists())
        pass_check("VERIFIED_BACKUP_RESTORE",verify_backup(backup)==manifest
            and recovery["restored_files"]==len(manifest["files"])
            and recovery["runtime_state"]["state"]=="halted"
            and recovery["automatic_resume"] is False
            and not (restored/"owned-input.csv").exists()
            and not (restored/"owned-output.csv").exists()
            and not (restored/"owned-scoped-output.csv").exists())
        now[0]+=timedelta(seconds=1)
        with RuntimeGuard(restored,clock=clock) as reopened:
            pass_check("RESTART_REQUIRES_RESUME",reopened.is_set())
            _denied(lambda:reopened.simulated_invoice_action("find",plan_id),PermissionError)
            _denied(lambda:reopened.operator_action("thread_history",plan_id,**scope),PermissionError)
            _denied(lambda:reopened.prepare_advisory_process(plan_id),PermissionError)
            reopened.resume()
            with AdvisoryAttemptStore(restored/ADVISORY_DB,existing_only=True) as ledger:
                restored_advisory=ledger.status(plan_id,halted=reopened.is_set())
            pass_check("DURABLE_ADVISORY_AUDIT",restored_advisory==advisory
                       and ADVISORY_DB in {row["name"] for row in manifest["files"]})
            _denied(lambda:reopened.prepare_advisory_process(plan_id),PermissionError)
            budget=reopened.council_action("advisory_status",plan_id)
            _false(budget,("current_decision","execution_eligible","external_authority","dispatch_enabled",
                           "independently_verified","commercial_facts_verified","release_eligible"))
            pass_check("RESTORED_ADVISORY_NO_REPLAY",budget["historical_only"] is True
                       and budget["state"]=="REVIEWED" and budget["attempts_used"]==1
                       and budget["next_attempt"] is None and not reopened.advisory_process_pending())
            recovered_thread=reopened.operator_action("thread_history",plan_id,**scope)
            recovered_draft=reopened.operator_action("history",plan_id,draft_id=draft_id)
            recipients=reopened.operator_action("recipient_history",plan_id,draft_id=draft_id,limit=100)
            # Restore the saved fingerprint only. Supply both files from outside the restore.
            _check_recipient_file(reopened, plan_id, scope, candidate, evidence, matches=True)
            _check_recipient_file(reopened, plan_id, scope, candidate, reply, matches=False)
            restored_event = recovered_thread["events"][0]
            event_review = reopened.operator_action("thread_scout", plan_id, **scope,
                expected_head=thread["head_sha256"], event_sha256=restored_event["event_sha256"])
            _false(event_review, (*THREAD_FLAGS, "execution_eligible"))
            draft_review = event_review["draft_review"]
            from .operator_scenarios import validate_draft_evidence
            validate_draft_evidence(recovered_draft["draft"], draft_review)
            _check(event_review["historical_only"] is True
                   and event_review["draft_id"] == draft_review["draft_id"] == draft_id
                   and event_review["recipient_id"] == candidate["recipient_id"]
                   and event_review["recipient_reference"] == candidate["evidence_reference"]
                   and event_review["thread_id"] == thread["thread_id"]
                   and event_review["head_sha256"] == thread["head_sha256"]
                   and event_review["event_sha256"] == restored_event["event_sha256"]
                   and event_review["event_reference"] == restored_event["evidence_reference"]
                   and draft_review["evidence"] == reopened.council_action("scout_evidence", plan_id)
                   and "OWNER_APPROVAL_REQUIRED" in draft_review["evidence"]["blockers"],
                   "RESTORED_EVENT_SCOUT")
            for selected_file, matches in ((reply, True), (evidence, False)):
                checked = reopened.operator_action("thread_evidence", plan_id, **scope,
                    expected_head=thread["head_sha256"], event_sha256=restored_event["event_sha256"],
                    evidence_path=selected_file, confirmed=True)
                _false(checked, (*THREAD_FLAGS, "execution_eligible"))
                _check(checked["historical_only"] is True and checked["byte_match"] is matches
                       and checked["status"] == ("BYTE_MATCH" if matches else "BYTE_MISMATCH")
                       and checked["draft_id"] == scope["draft_id"]
                       and checked["recipient_id"] == scope["recipient_id"]
                       and checked["thread_id"] == thread["thread_id"]
                       and checked["event_sha256"] == restored_event["event_sha256"]
                       and checked["head_sha256"] == thread["head_sha256"]
                       and checked["expected_reference"] == restored_event["evidence_reference"]
                       and checked["observed_reference"] == fingerprint(selected_file, halted=reopened.is_set(),
                                                                       halt_check=reopened.is_set),
                       "THREAD_EVIDENCE")
            pass_check("DURABLE_CORRESPONDENCE_HISTORY",recovered_thread==thread
                and recovered_draft==rfq and len(recipients["rows"])==1
                and recipients["rows"][0]==saved)
            _false(recovered_thread,("external_authority","send_enabled","recipient_verified",
                                     "reply_authenticated","delivery_verified","commitment_enabled"))
            # Historical recovery is not renewal of expired source or recipient authority.
            _denied(lambda:reopened.operator_action("thread_open",plan_id,**scope,
                supplier=supplier,confirmed=True),ValueError)
            pass_check("RESTORED_CORRESPONDENCE_HISTORICAL_ONLY",
                reopened.operator_action("thread_history",plan_id,**scope)==thread)
            history=reopened.council_action("history",plan_id)
            pass_check("DURABLE_COUNCIL_AUDIT",history["attempts_used"]==2
                and all(row["audit_state"]=="RECORDED" for row in history["attempts"]))
            recovered=reopened.csv_obligation_action("history",plan_id,obligation_id=obligation["obligation_id"])
            finance=FinanceWorkspace(recovered,action=reopened.simulated_invoice_action,blocked_check=reopened.is_set)
            pass_check("DURABLE_OBLIGATION_AND_RECEIPTS",recovered==obligation and finance.refresh()==partial)
            pass_check("SCOPED_PROVENANCE_RECOVERED",recovered["scout_review"]==provenance
                and recovered["scout_review"]["review_scope_sha256"]==service_scope)
            _denied(lambda:reopened.register_scoped_service_files(plan_id,**scoped_args,
                artifact_path=scoped_output,expected_pins=scoped_pins),ValueError)
            pass_check("RESTORED_SCOPED_REVIEW_HISTORICAL_ONLY",reopened.csv_obligation_action(
                "history",plan_id,obligation_id=obligation["obligation_id"])==obligation)
            now[0]=_START+timedelta(days=53)
            final=finance.payment("SIM-OWNEDFINAL","124.87",final_day.isoformat(),confirmed=True)
            pass_check("EXACT_SETTLEMENT",final["state"]=="SIMULATED_SETTLED"
                and final["simulated_received_cents"]==20000 and final["simulated_outstanding_cents"]==0)
            late=finance.projection((due+timedelta(days=1)).isoformat())
            pass_check("FUTURE_RECEIPT_EXCLUDED",late["simulated_overdue_cents"]==12487
                and late["future_dated_receipts_cents"]==12487 and late["days_overdue"]==1)
            allocation=finance.cashflow(final_day.isoformat(),"2500")
            pass_check("PROTECTED_RESERVE_MODEL",allocation["modeled_total_cost_cents"]==0
                and allocation["modeled_net_as_of_cents"]==20000 and allocation["allocation_modeled"] is True
                and allocation["modeled_protected_reserve_cents"]==5000
                and allocation["modeled_reinvestment_cents"]==15000)
            _false(allocation,("payment_received","revenue_realized","funds_available",
                               "reinvestment_authorized","external_authority","zero_capital_verified"))
            pass_check("FINAL_LEDGER_STABLE",finance.refresh()==final and output.read_bytes()==_EXPECTED)
            if desktop:
                # Only the owned scratch restore can receive this disposable legacy
                # fixture. No owner identity or credential is supplied by the caller.
                from secrets import token_hex
                from .owner_authorization_epoch import OwnerAuthorizationEpoch
                from .owner_passphrase import _initialize_disabled_owner
                from .owner_runtime_review import OWNER_AUTHORIZATION_DB

                stores = tuple(restored / name for name in
                               ("operator.sqlite3", "operator-recipients.sqlite3", "operator-threads.sqlite3"))
                before = tuple(path.read_bytes() for path in stores)
                subject, phrase = token_hex(16), token_hex(24)
                _initialize_disabled_owner(restored, subject, phrase)
                epoch = OwnerAuthorizationEpoch(restored / OWNER_AUTHORIZATION_DB)
                epoch.change(subject, expected=1, enabled=True)
                try:
                    reviewed_owner = _exercise_restored_review(
                        reopened, epoch, subject, phrase, plan_id, rfq["draft"], candidate, evidence, reply, thread)
                finally:
                    if epoch.current(subject) == (2, True):
                        epoch.change(subject, expected=2, enabled=False)
                _check(before == tuple(path.read_bytes() for path in stores), "OWNER_HISTORY_CHANGED")
            payload=dict(format=FORMAT,mode="OWNED_OFFLINE_FIXTURE_ONLY",checks=checks,
                fixture_transport_calls=counts["fixture_transport_calls"],external_requests=counts["external_requests"],
                source_page_sha256=report["page_sha256"][0],plan_id=plan_id,
                capability_catalog_sha256=ranking["capability_catalog_sha256"],
                council_attempts=history["attempts_used"],
                council_report_sha256=reviewed["report_sha256"],
                advisory_attempts=restored_advisory["attempts_used"],
                advisory_review_sha256=restored_advisory["attempts"][0]["review_sha256"],
                assumption_references=reviewed["snapshot"]["referenced"],
                restored_database_count=recovery["restored_files"],
                correspondence_thread_id=recovered_thread["thread_id"],
                correspondence_head_sha256=recovered_thread["head_sha256"],
                correspondence_event_count=len(recovered_thread["events"]),
                independently_verified_assumptions=0,artifact_sha256=preview["report"]["artifact_sha256"],
                qa_report_sha256=preview["report"]["report_sha256"],
                obligation_id=obligation["obligation_id"],obligation_head_sha256=obligation["head_sha256"],
                scout_review_scope_sha256=service_scope,
                scout_review_sha256=provenance["review"]["review_sha256"],
                invoice_id=invoice["invoice_id"],receipt_head_sha256=final["head_sha256"],
                allocation_sha256=allocation["projection_sha256"],
                modeled_pre_payment_exposure_cents=0,modeled_probability_adjusted_net_cents=12000,
                hypothetical_gross_cents=20000,hypothetical_received_cents=final["simulated_received_cents"],
                hypothetical_outstanding_cents=final["simulated_outstanding_cents"],
                hypothetical_protected_reserve_cents=allocation["modeled_protected_reserve_cents"],
                hypothetical_reinvestment_cents=allocation["modeled_reinvestment_cents"],
                **dict.fromkeys(_FLAGS,False))
    # Return only after the isolated temporary directory was cleaned up.
    return dict(payload,report_sha256=_digest(_json(payload))), reviewed_owner


if __name__=="__main__":
    print(_json(run_diagnostic(confirmed=True)))
