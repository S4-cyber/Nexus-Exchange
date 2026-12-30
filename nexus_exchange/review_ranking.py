"""Bounded deterministic ordering of historical Scout opportunities for review.

This is not evidence verification, an income predictor, or transaction authority.
One archive read snapshot is used; the newest exact-context plan is selected
without optimizing over alternative owner-declared assumptions.
"""
from decimal import Decimal
from .cash_feasibility import assess
from .checklist_store import _context, context_for
from .lead_store import _digest, _json, _now, _permit
from .owner_profile import normalize_profile, BLOCKED_REASONS
from .scenario_store import ScenarioStore
from .schedule_feasibility import assess_schedule, _iso
from .scout import _timestamp
from .operator_capabilities import assess_lead, assess_requirements, catalog as capability_catalog

MAX_SCAN=100
TIERS=(
    "MODEL_FITS_UNVERIFIED","MODEL_UNRESOLVED","MODEL_DOES_NOT_FIT",
    "SOURCE_REVIEW_REQUIRED","CONTRACTOR_INTELLIGENCE_ONLY","SOURCE_NOT_SELECTED",
)
DAY_US=86400*1000000


def _collection_wait(now, schedule, saved):
    finish=schedule["modeled_delivery_finish"]
    delay=saved["scenario"]["payment_days_after_delivery"]
    if finish is None or delay is None:
        return None
    elapsed=_timestamp(finish)-now
    # Exact elapsed time, including the modeled wait until contract start.
    return elapsed.days*DAY_US+elapsed.seconds*1000000+elapsed.microseconds+delay*DAY_US


def _source_tier(lead):
    fit=lead["profile_fit"]
    if fit["reason"]=="SOURCE_NOT_SELECTED":
        return "SOURCE_NOT_SELECTED"
    if lead["source"]=="usaspending":
        return "CONTRACTOR_INTELLIGENCE_ONLY"
    if (fit["priority"]>=3 or not lead["research_candidate_at_collection"]
            or lead["collection_truncated"] or BLOCKED_REASONS.intersection(lead["blockers"])):
        return "SOURCE_REVIEW_REQUIRED"
    return None


def _sort_key(row):
    tier=TIERS.index(row["review_tier"])
    # Compare hypothetical economics only for complete, positive, source-fit
    # models. Missing/negative values do not accidentally sort as zero.
    if tier==0:
        return (tier,row["profile_priority"],row["modeled_cash_exposure"],
                row["modeled_collection_wait_us"],row["modeled_expected_net"].copy_negate())
    return (tier,row["profile_priority"])


class RankingStore(ScenarioStore):
    def rank_review(self,*,profile,now,source=None,query="",limit=25,scan_limit=100,
                    operator_focus=False,halted=None,cycle_observations=None):
        """Rank a bounded window selected by existing profile/history ordering.

        All returned rows are for research only. A truncated scan never claims
        a global rank. Neither arbitrary score weights nor evidence assertions
        can override a source hold. The trusted caller supplies the profile,
        clock and halt state; no profile authentication is implied.
        """
        _permit(halted)
        now=_now(now)
        profile=normalize_profile(profile)
        if type(operator_focus) is not bool:
            raise ValueError("explicit boolean operator focus required")
        if (type(scan_limit) is not int or not 1<=scan_limit<=MAX_SCAN
                or type(limit) is not int or not 1<=limit<=scan_limit):
            raise ValueError("invalid ranking bounds")
        self.db.execute("BEGIN")
        try:
            history=self.browse(now=now,profile=profile,source=source,query=query,
                                limit=scan_limit,halted=halted,cycle_observations=cycle_observations)
            rows=[]
            for lead in history["leads"]:
                row=self._rank_row(lead,profile,now,halted)
                if cycle_observations is not None:
                    row["source_blockers"]=tuple(lead["blockers"])
                rows.append(row)
            # Optional hint-first ordering only within existing review tier.
            # Source holds and adverse financial tiers retain precedence.
            if operator_focus:
                rows.sort(key=lambda row:(_sort_key(row)[0],
                    row["operator_capability"]["review_priority"],*_sort_key(row)[1:]))
            else:
                rows.sort(key=_sort_key)
            if cycle_observations is not None:
                # Keep every review tier and its ordering within each group.
                # A recent hold stays a hold even when shown before older work.
                rows.sort(key=lambda row: (row["source"],row["context"]["lead_key"],
                          row["context"]["observation_sha256"]) not in cycle_observations)
            self.db.execute("COMMIT")
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise
        result = dict(format="nexus-scout-review-ranking-v1",evaluated_at=_iso(now),
            profile_revision=history["profile_revision"],pathway=profile["mode"],
            matched=history["matched"],evaluated=len(rows),returned=min(len(rows),limit),
            scan_truncated=history["truncated"],output_truncated=len(rows)>limit,
            global_ranking=False,operator_focus=operator_focus,
            capability_catalog_sha256=capability_catalog(halted=halted)["catalog_sha256"],
            implemented_hint_count=sum(row["operator_capability"]["state"]=="IMPLEMENTED_TITLE_HINT_ONLY" for row in rows),
            rows=rows[:limit],independently_verified=False,
            execution_eligible=False,external_authority=False)

        if cycle_observations is not None:
            result["returned_latest"] = history["returned_latest"]
        return result

    def review_requirements(self, context, requirements, *, profile, now, halted=None):
        """Bind declared service structure to a current exact Scout observation.

        This is a read-only advisory projection, never an execution contract.
        The caller supplies the trusted local profile, clock and halt state.
        No title match or declaration overrides the independently derived hold.
        """
        _permit(halted)
        context = _context(context)
        profile = normalize_profile(profile)
        now = _now(now)
        self.db.execute("BEGIN")
        try:
            lead = self._current(context, profile, now, halted)
            hold = _source_tier(lead)
            hint = assess_lead(lead, source_hold=hold, halted=halted)
            declaration = assess_requirements(requirements, halted=halted)
            if hint["catalog_sha256"] != declaration["catalog_sha256"]:
                raise ValueError("capability catalogue changed during review")
            held = hint["state"] == "SOURCE_HELD"
            state = ("SOURCE_HELD" if held else
                     "DECLARED_STRUCTURE_FITS" if declaration["declared_structure_fits"]
                     else "DECLARED_STRUCTURE_UNRESOLVED_OR_UNSUPPORTED")
            payload = dict(format="nexus-scoped-service-review-v1",
                context=context, evaluated_at=_iso(now), state=state,
                source_hold=hold, source_blockers=list(lead["blockers"]),
                title_assessment_sha256=hint["assessment_sha256"],
                title_hint_matches_declared_service=declaration["capability_id"] in hint["capability_ids"],
                requirements_assessment=declaration,
                source_bytes_checked=False, requirements_verified=False,
                commercial_facts_verified=False, zero_capital_verified=False,
                delivery_feasibility_verified=False, independently_verified=False,
                execution_eligible=False, external_authority=False, dispatch_enabled=False)
            result = dict(payload, review_sha256=_digest(_json(payload)))
            self.db.execute("COMMIT")
            return result
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def _rank_row(self,lead,profile,now,halted):
        context=context_for(lead)
        source_tier=_source_tier(lead)
        reasons=list(lead["blockers"])+[lead["profile_fit"]["reason"],
                                       "REVIEW_ORDER_ONLY_NOT_VERIFIED"]
        if lead["collection_truncated"]:
            reasons.append("COLLECTION_TRUNCATED")
        plans=self.list(context,limit=2,halted=halted)
        chosen=None
        exposure=expected=wait=None
        budget_fit=schedule_fit=None
        scenario_hash=schedule_hash=None
        model_tier="MODEL_UNRESOLVED"
        if not plans:
            reasons.append("NO_CURRENT_SCENARIO")
        elif _timestamp(plans[0]["created_at"])>now:
            reasons.append("SCENARIO_IN_FUTURE")
        elif len(plans)>1 and plans[0]["created_at"]==plans[1]["created_at"]:
            reasons.append("LATEST_SCENARIO_AMBIGUOUS")
        elif _timestamp(context["retrieved_at"])>now:
            reasons.append("OBSERVATION_IN_FUTURE")
        else:
            saved=plans[0]
            chosen=saved["plan_id"]
            cash=assess(lead=lead,profile=profile,scenario=saved["scenario"],halted=halted)
            schedule=assess_schedule(lead=lead,profile=profile,scenario=saved["scenario"],
                                     plan=saved["plan"],now=now,halted=halted)
            exposure=cash["modeled_cash_exposure"]
            expected=cash["modeled_expected_net"]
            budget_fit=cash["modeled_budget_fit"]
            schedule_fit=schedule["modeled_schedule_fit"]
            wait=_collection_wait(now,schedule,saved)
            scenario_hash=cash["scenario_sha256"]
            schedule_hash=schedule["schedule_sha256"]
            reasons.extend(cash["reasons"])
            reasons.extend(schedule["reasons"])
            if budget_fit is False or schedule_fit is False or (expected is not None and expected<=0):
                model_tier="MODEL_DOES_NOT_FIT"
            elif (budget_fit is True and schedule_fit is True and exposure is not None
                    and expected is not None and expected>0 and wait is not None and wait>=0):
                model_tier="MODEL_FITS_UNVERIFIED"
            else:
                reasons.append("MODELED_INPUTS_UNRESOLVED")
        return dict(source=lead["source"],title=lead["title"],source_url=lead["source_url"],
            notice_id=lead["notice_id"],context=context,profile_priority=lead["profile_fit"]["priority"],
            review_tier=source_tier or model_tier,model_tier=model_tier,plan_id=chosen,
            scenario_sha256=scenario_hash,schedule_sha256=schedule_hash,
            modeled_cash_exposure=exposure,modeled_expected_net=expected,
            modeled_collection_wait_us=wait,modeled_budget_fit=budget_fit,modeled_schedule_fit=schedule_fit,
            operator_capability=assess_lead(lead,source_hold=source_tier,halted=halted),
            reasons=tuple(dict.fromkeys(reasons)),independently_verified=False,
            genesis_verified=False,execution_eligible=False,external_authority=False)
