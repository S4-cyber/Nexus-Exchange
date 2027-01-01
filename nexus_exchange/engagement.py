"""One bounded engagement cycle. The desktop owns the repeating schedule."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from uuid import uuid4

from . import canada_search, fts_search, sam_search, ted_search, cf_search
from .discovery_phrases import PUBLIC_SOURCES, starter_cpv, fts_window, cf_window, sam_starter_scope, ted_starter_scope
from .account_providers import balances, planning_limit, renew_document
from .account_vault import AccountVault, sam_renewal_status
from .cycle_history import BRIEF as BRIEF, CycleHistory
from .shortlist_review import (SHORTLIST_LIMIT, bind_observation, observation_label,
                               observation_state, review_scope_text)
from .cycle_recovery import CycleRecovery, CycleMaintenanceRequired
from .event_store import EventStore
from .activity_feed import ActivityFeed, finding_row
from .engagement_files import run_files
from .lead_store import ArchiveCapacityError, LeadStore, SOURCES, MAX_BATCH
from .operator_capabilities import assess_lead, CSV_ID, JSON_ID, PROFILE_ID, RECONCILE_ID
from .review_ranking import MAX_SCAN, RankingStore
from .research_queue import next_check
from .scout_discovery import (build_plan, execute_discovery, load_profile, NoSavedProfile,
                              READY, SOURCE_LABELS)

SERVICES = ((CSV_ID, "csv"), (JSON_ID, "json"), (PROFILE_ID, "data quality"), (RECONCILE_ID, "reconciliation"))


def utcnow():
    return datetime.now(timezone.utc)


def ensure_active(stopped):
    if stopped() is not False:
        raise PermissionError("Engagement halted.")


def search_default(source, term, now, stopped, key):
    kwargs = dict(approved=True, halt_check=stopped)
    if source == "uk_tender":
        return fts_search.search(fts_search.FtsQuery(now-timedelta(days=1), now), **kwargs)
    if source == "canada":
        return canada_search.search(canada_search.CanadaQuery(term), **kwargs)
    today = now.date()
    if source == "sam" and key:
        return sam_search.search(sam_search.Query(today-timedelta(days=14), today, term), key, **kwargs)
    raise ValueError("Unsupported baseline source.")


def search_starter(source, now, stopped, *, prefixes=()):
    """One consented, bounded public source; no capability or commercial claim."""
    ensure_active(stopped)
    kwargs = dict(approved=True, halt_check=stopped)
    if source == "canada":
        return canada_search.search(canada_search.CanadaStarterQuery(include_general=True), **kwargs)
    if source == "uk_tender":
        return fts_search.search(fts_search.FtsQuery(*fts_window(now)), **kwargs)
    if source == "ted":
        prefix, start, end = ted_starter_scope(now, prefixes)
        return ted_search.search(ted_search.TedQuery(prefix, start, end), **kwargs)
    if source == "uk_contracts":
        prefix = starter_cpv(now, prefixes)
        start, end = cf_window(now)
        return cf_search.search(cf_search.CfQuery(start, end, prefix), **kwargs)
    raise ValueError("Unsupported starter source.")


def search_sam_starter(now, stopped, key, *, keywords=()):
    """One automatic SAM page per engaged cycle; preserve role-based API limits."""
    ensure_active(stopped)
    start, end, term, kind = sam_starter_scope(now, keywords)
    query = sam_search.Query(start, end, term, kind)
    return sam_search.search(query, key, approved=True, halt_check=stopped, request_limit=1)


def source_coverage_detail(source, report, saved=None):
    """Bounded, local coverage summary; never infer a current open-job count."""
    if type(report) is not dict:
        return "Notice counts unavailable."
    returned, rows = report.get("returned"), report.get("leads")
    if (type(returned) is not int or not 0 <= returned <= 75
            or type(rows) is not list or len(rows) != returned
            or any(type(row) is not dict for row in rows)
            or (saved is not None and (type(saved) is not int or not 0 <= saved <= returned))):
        return "Notice counts unavailable."
    parts = []
    total = report.get("reported_total")
    total_valid = False
    if source == "canada":
        scanned = report.get("source_row_count")
        if (type(scanned) is int and type(total) is int
                and returned <= total <= scanned <= canada_search.MAX_ROWS):
            total_valid = True
            parts.append(f"{scanned} dataset rows scanned")
            title_count = report.get("title_match_count")
            desc_count = report.get("description_only_match_count")
            general_count = report.get("general_match_count")
            if (type(title_count) is int and type(desc_count) is int and type(general_count) is int and
                    all(0 <= value <= total for value in (title_count,desc_count,general_count)) and
                    title_count + desc_count + general_count == total):
                parts.extend((f"{title_count} title matches", f"{desc_count} description-only matches"))
                if general_count:
                    parts.append(f"{general_count} other reported-open tenders")
            else:
                parts.append(f"{total} matching dataset rows; match breakdown unavailable")
    elif type(total) is int and returned <= total <= 2**63-1:
        total_valid = True
        parts.append(f"{total} provider-reported matches")
    parts.append(f"{returned} notices returned")
    if all(type(row.get("research_candidate")) is bool for row in rows):
        candidates = sum(row["research_candidate"] for row in rows)
        parts.extend((f"{candidates} research candidates at collection", f"{returned-candidates} held"))
    else:
        parts.append("candidate/held counts unavailable")
    if saved is not None:
        parts.append(f"{saved} observations saved")
    detail = " · ".join(parts) + "."
    if report.get("truncated") is True:
        detail += " Search capped; coverage incomplete."
    elif total_valid and type(total) is int and total > returned:
        detail += " Match count exceeds returned notices; coverage incomplete."
    if source == "canada":
        freshness = report.get("dataset_freshness")
        messages = {
            "DATASET_FRESHNESS_UNVERIFIED": "Dataset freshness unverified; review holds retained.",
            "DATASET_STALE": "Dataset is stale; research holds retained until a fresh snapshot.",
            "DATASET_TIMESTAMP_IN_FUTURE": "Dataset timestamp is in the future; check clock and provider metadata.",
        }
        if type(freshness) is str and freshness in messages:
            detail += " " + messages[freshness]
    if returned == 0:
        detail += " No notices in this search scope; not proof of no open opportunities."
    return detail


def source_failure_detail(error):
    """Translate only known adapter failure codes, never echo external text."""
    if type(error) is not sam_search.SearchError or len(error.args) != 1 or type(error.args[0]) is not str:
        return "Provider response could not be used."
    code = error.args[0]
    if code == "TED_HTTP_FAILURE_400":
        return "TED rejected the search query (HTTP 400); update the adapter/query. No new coverage."
    if code in ("TED_HTTP_FAILURE_401", "TED_HTTP_FAILURE_403"):
        return "TED denied public search access; check network/provider availability. No new coverage."
    if code == "TED_PROVIDER_TIMEOUT":
        return "TED search timed out; the next bounded cycle can retry. No new coverage."
    canada_errors = {
        "CANADA_CSV_HEADER_INVALID": "Required CSV header missing, duplicated or incompatible.",
        "CANADA_CSV_STATUS_COLUMN_INVALID": "Required notice status column missing or ambiguous.",
        "CANADA_CSV_ROW_LIMIT": "Snapshot exceeded the reviewed row limit.",
        "CANADA_CSV_ROW_WIDTH_INVALID": "Snapshot contains a row with an unexpected column count.",
        "CANADA_CSV_REFERENCE_INVALID": "Snapshot contains an unsupported notice reference format.",
        "CANADA_CSV_DUPLICATE_REFERENCE": "Snapshot contains duplicate notice references; identity unresolved.",
    }
    if code in canada_errors:
        return "CanadaBuys CSV validation failed: " + canada_errors[code] + " No new coverage; existing findings are retained."
    if code == "CANADA_CSV_INVALID_OR_SCHEMA_CHANGED":
        return "CanadaBuys CSV validation failed (response validation: schema, reference or row integrity). Review the adapter; no new coverage."
    if code == "CANADA_RESPONSE_TOO_LARGE_OR_INVALID":
        return "CanadaBuys snapshot was oversized, incomplete or had invalid HTTP framing. Review feed compatibility; no new coverage."
    if code in ("TED_RATE_LIMIT_STOP", "FTS_RATE_LIMIT_STOP", "SAM_RATE_LIMIT_STOP",
                "CANADA_RATE_LIMIT_STOP", "USASPENDING_RATE_LIMIT_STOP"):
        return "Provider rate limit reached; research paused for this cycle."
    if code in ("CF_LOCAL_COOLDOWN", "CF_LOCAL_REQUEST_BUSY"):
        return "Provider request cooldown or busy state; no new search performed."
    if code == "SAM_HTTP_FAILURE_401":
        return "SAM.gov authentication failed; key may be invalid or expired. Review Accounts."
    if code in ("CANADA_ACCESS_DENIED_STOP", "CF_ACCESS_OR_RATE_LIMIT_STOP",
                "SAM_HTTP_FAILURE_403"):
        return "Provider access denied or restricted; review source access."
    if code in ("TED_TRANSPORT_FAILURE", "FTS_TRANSPORT_FAILURE", "CF_TRANSPORT_FAILURE",
                "CANADA_TRANSPORT_FAILURE", "SAM_TRANSPORT_FAILURE", "USASPENDING_TRANSPORT_FAILURE"):
        return "Provider connection failed; check network access."
    if code == "SAM_NO_DATA_OR_NOT_FOUND":
        return "Provider reported not found or no data; availability unconfirmed."
    if code in ("SAM_RESPONSE_CONTAINS_CREDENTIAL", "SAM_REPORT_CONTAINS_CREDENTIAL"):
        return "Response withheld to protect protected data; review account settings."
    if code in ("TED_RESPONSE_TOO_LARGE", "TED_RESPONSE_TOO_LARGE_OR_INVALID",
                "FTS_RESPONSE_TOO_LARGE_OR_INVALID", "CF_RESPONSE_TOO_LARGE",
                "CF_RESPONSE_TOO_LARGE_OR_INVALID", "CANADA_RESPONSE_TOO_LARGE_OR_INVALID",
                "SAM_RESPONSE_TOO_LARGE", "SAM_RESPONSE_TOO_LARGE_OR_INVALID",
                "USASPENDING_RESPONSE_TOO_LARGE", "USASPENDING_RESPONSE_TOO_LARGE_OR_INVALID"):
        return "Response exceeded size limit or failed byte validation; coverage unavailable."
    if code in ("TED_RESPONSE_INVALID_OR_INCONSISTENT", "FTS_RESPONSE_INVALID_OR_INCONSISTENT",
                "CF_RESPONSE_INVALID_OR_INCONSISTENT", "CF_RESPONSE_MEDIA", "CANADA_CSV_INVALID_OR_SCHEMA_CHANGED",
                "SAM_RESPONSE_INVALID_OR_INCONSISTENT", "USASPENDING_RESPONSE_INVALID_OR_INCONSISTENT",
                "TED_NO_VALID_PAGE", "FTS_NO_VALID_PAGE", "SAM_NO_VALID_PAGE", "USASPENDING_NO_VALID_PAGE",
                "CANADA_CLOCK_MOVED_BACKWARD"):
        return "Provider response validation failed; no new coverage inferred."
    if (code in ("TED_HTTP_FAILURE", "FTS_HTTP_FAILURE", "CANADA_HTTP_FAILURE", "SAM_HTTP_FAILURE",
                 "USASPENDING_HTTP_FAILURE", "CF_HTTP_FAILURE")
            or (len(code) == len("SAM_HTTP_FAILURE_500") and code.startswith("SAM_HTTP_FAILURE_")
                and code[-3:].isascii() and code[-3:].isdigit() and 100 <= int(code[-3:]) <= 599)):
        return "Provider HTTP error; availability unconfirmed."
    return "Provider response could not be used."


def read_bank(vault, stopped, now):
    record = vault.load("bank")
    if record is None:
        return None
    if 0 <= now.timestamp() - record.get("checked", 0) < 86400:
        return record
    ensure_active(stopped)
    # Cache both successful and unavailable readings to respect the provider's daily cadence.
    update = dict(record, available=None, as_of=None, checked=int(now.timestamp()))
    try:
        update.update(balances(record["access"]))
    finally:
        ensure_active(stopped)
        vault.save("bank", update)
    return update


def _shortlist_next_step(review, capability):
    """Route review work by blockers before suggesting capability-specific work."""
    states = ("IMPLEMENTED_TITLE_HINT_ONLY", "NO_IMPLEMENTED_TITLE_HINT", "SOURCE_HELD")
    tiers = ("MODEL_FITS_UNVERIFIED", "MODEL_UNRESOLVED", "MODEL_DOES_NOT_FIT",
             "SOURCE_REVIEW_REQUIRED", "CONTRACTOR_INTELLIGENCE_ONLY", "SOURCE_NOT_SELECTED")
    state = capability["state"]
    if state not in states or review not in states + tiers:
        raise ValueError("Unknown shortlist review state.")
    if review == "CONTRACTOR_INTELLIGENCE_ONLY":
        return "Use this award history for contractor intelligence only, not as an open opportunity."
    if review == "SOURCE_NOT_SELECTED":
        return "Review source preferences before considering this opportunity."
    if state == "SOURCE_HELD" or review in ("SOURCE_HELD", "SOURCE_REVIEW_REQUIRED"):
        return "Resolve the source hold before further task preparation."
    if review == "MODEL_DOES_NOT_FIT":
        return "Hold this scenario; review costs, schedule and payment assumptions before reconsidering."
    if review == "MODEL_UNRESOLVED":
        return "Complete unresolved scenario assumptions before Council review; do not treat this as executable work."
    return capability["review_tasks"][0]


def _cycle_review(row, key, observation, batch, blockers):
    """Explain holds from the same snapshot that determined the review tier."""
    bind_observation(row, key, observation, batch)
    notes = []
    if not row["observed_this_cycle"]:
        notes.append("Recheck the source before using this archived version.")
    if "OBSERVATION_IN_FUTURE" in blockers:
        notes.append("The retrieval time is in the future. Check the clock.")
    elif "OBSERVATION_STALE" in blockers:
        notes.append("This observation is over 24 hours old.")
    if "REPORTED_DEADLINE_PASSED" in blockers:
        notes.append("The reported closing time has passed.")
    elif "REPORTED_DEADLINE_DATE_PASSED_OR_TODAY" in blockers:
        notes.append("The reported closing date is today or earlier.")
    notes.append(next_check(blockers))
    if row["observed_this_cycle"]:
        notes.append(row["next_step"])
    row["next_step"] = " ".join(notes)


def compile_brief(path, profile, bank, now, stopped, *, observations=None, with_scope=False):
    """Optionally include counts from the same archive snapshot as the rows."""
    ensure_active(stopped)
    if type(with_scope) is not bool or (with_scope and observations is None):
        raise ValueError("Cycle observations required for review counts.")
    batch = None if observations is None else frozenset(observations)
    if batch is not None and profile is not None:
        batch = frozenset(ref for ref in batch if ref[0] in profile["sources"])

    def finish(rows, snapshot, evaluated):
        ensure_active(stopped)
        if with_scope and batch is not None:
            return rows, dict(latest=snapshot["matched"], evaluated=evaluated,
                              returned_latest=snapshot["returned_latest"], returned_versions=len(batch))
        return rows

    if profile is not None:
        effective = dict(profile, budget=format(planning_limit(profile, bank, now.timestamp()), ".2f"))
        with RankingStore(path) as store:
            ranks = store.rank_review(profile=effective, now=now, halted=False,
                                      operator_focus=True, limit=SHORTLIST_LIMIT, scan_limit=MAX_SCAN, cycle_observations=batch)
        ensure_active(stopped)
        rows = []
        for row in ranks["rows"]:
            ensure_active(stopped)
            if row["source"] not in profile["sources"]:
                continue
            review = row["review_tier"]
            capability = row["operator_capability"]
            if capability["state"] == "SOURCE_HELD" and review in (
                    "MODEL_FITS_UNVERIFIED", "MODEL_UNRESOLVED", "MODEL_DOES_NOT_FIT"):
                review = "SOURCE_REVIEW_REQUIRED"
            rows.append(dict(title=row["title"], source=row["source"], notice_id=row["notice_id"],
                url=row["source_url"], review=review,
                next_step=_shortlist_next_step(review, capability)))
            if batch is not None:
                context = row["context"]
                _cycle_review(rows[-1], context["lead_key"], context, batch, row["source_blockers"])
        return finish(rows, ranks, ranks.get("evaluated"))
    with LeadStore(path) as store:
        history = store.browse(now=now, halted=False, limit=MAX_SCAN, cycle_observations=batch)
        leads = history["leads"]
    ensure_active(stopped)
    rows = []
    for lead in leads:
        ensure_active(stopped)
        fit = assess_lead(lead, source_hold=None, halted=False)
        rows.append(dict(title=lead["title"], source=lead["source"], notice_id=lead["notice_id"], url=lead["source_url"],
                         review=fit["state"], next_step=_shortlist_next_step(fit["state"], fit)))
        if batch is not None:
            _cycle_review(rows[-1], lead["key"], lead, batch, lead["blockers"])
    order = ("IMPLEMENTED_TITLE_HINT_ONLY", "NO_IMPLEMENTED_TITLE_HINT", "SOURCE_HELD")
    rows.sort(key=lambda r: (r.get("observed_this_cycle") is False, order.index(r["review"])))
    return finish(rows[:SHORTLIST_LIMIT], history, len(rows))


CAPACITY_UNAVAILABLE = "Scout archive capacity could not be verified. Review local storage."


def capacity_messages(capacity):
    remaining = capacity["observation_remaining"]
    receipts = capacity["receipt_remaining"]
    if not capacity["full_batch_fits"]:
        return (f"Only {remaining} observation slots remain; a full bounded search needs {MAX_BATCH}. Review archive capacity before searching.", None, "")
    if receipts == 0:
        return (None, "Search receipt archive is full. Review search history capacity before searching.", "")
    parts = []
    if remaining <= 4*MAX_BATCH:
        parts.append(f"Archive had {remaining} observation slots before search.")
    if receipts is not None and receipts <= 10:
        parts.append(f"Search history had {receipts} receipt slots before search.")
    return (None, None, " ".join(parts))


def cycle(directory, stopped, progress, *, default_search=search_default, clock=utcnow,
          starter=False, starter_fetch=search_starter):
    if type(starter) is not bool:
        raise ValueError("explicit starter mode required")
    directory = Path(directory)
    ensure_active(stopped)
    try:
        event = EventStore(directory / "events.sqlite3")
    except (ValueError, OSError, sqlite3.Error):
        raise CycleMaintenanceRequired("Scout cycle storage requires maintenance. Automatic engagement paused.") from None
    task = uuid4().hex
    activity: ActivityFeed | None = None
    report_digest = None
    def write_activity(rows):
        feed = activity
        if feed is None:
            raise CycleMaintenanceRequired("Scout activity storage is unavailable.")
        now = clock()
        recovery.write_activity(lambda: feed.put(task, rows, now))
    def stages(rows):
        write_activity([(task + "/" + key, state, title, detail) for key, state, title, detail in rows])
    def stage(key, state, title, detail=""):
        stages([(key, state, title, detail)])
    def journal(state):
        item = dict(task_id=task, target="Autonomous Scout cycle", state=state,
                    timestamp=clock().isoformat())
        if report_digest is not None and state in ("succeeded", "failed"):
            item["report_sha256"] = report_digest
        event.append(item)
    def settle(failed):
        if activity is not None:
            activity.settle(task, failed=failed)
    recovery = CycleRecovery(settle, journal, stopped)
    try:
        recovery.record("queued")
        recovery.record("running")
        try:
            activity = ActivityFeed(event.db)
        except (ValueError, OSError, sqlite3.Error):
            raise CycleMaintenanceRequired("Scout cycle storage requires maintenance. Automatic engagement paused.") from None
        try:
            profile = load_profile(directory, halt_check=stopped)
        except NoSavedProfile:
            profile = None
        sources = profile["sources"] if profile else (
            [*PUBLIC_SOURCES, "sam"] if starter else ["uk_tender", "canada", "sam"])
        stages([(s, "Pending", SOURCE_LABELS[s], "Queued for discovery.") for s in sources if starter or profile or s != "sam"] +
               [("brief", "Pending", "Compile review shortlist", ""),
                ("files", "Pending", "Process local work files", "")])
        vault = AccountVault(directory)
        notes, outcomes = [], []
        observations = set()
        try:
            grant = vault.load("docusign")
            if grant and grant["expires"] <= clock().timestamp() + 120:
                ensure_active(stopped)
                if grant.get("refresh"):
                    stage("document", "Engaged", "Renew DocuSign consent")
                    progress("Renewing DocuSign consent")
                    renewed = renew_document(grant)
                    ensure_active(stopped)
                    vault.save("docusign", renewed)
                    stage("document", "Completed", "Renew DocuSign consent")
                else:
                    stage("document", "Needs attention", "DocuSign consent", "Reconnect in Accounts.")
                    notes.append("DocuSign consent expired. Reconnect in Accounts when needed.")
        except (OSError, ValueError, KeyError, TypeError):
            ensure_active(stopped)
            stage("document", "Needs attention", "DocuSign consent", "Review the connection in Accounts.")
            notes.append("DocuSign connection needs attention in Accounts.")
        bank = None
        if profile and profile["mode"] == "catalyst":
            stage("budget", "Engaged", "Check planning budget")
            progress("Checking the planning budget")
            try:
                bank = read_bank(vault, stopped, clock())
            except (OSError, ValueError, KeyError, TypeError):
                notes.append("Bank balance unavailable. Review the connection in Accounts.")
            if planning_limit(profile, bank, clock().timestamp()) == 0:
                notes.append("Using a $0 planning limit. Check Accounts and your budget in Settings.")
                stage("budget", "Needs attention", "Check planning budget", "Review Accounts and Settings.")
            else:
                stage("budget", "Completed", "Check planning budget")
        stamp = clock()
        period = int(stamp.timestamp() // 3600)
        capability, term = SERVICES[period % len(SERVICES)]
        path = directory / "scout-leads.sqlite3"
        archive_hold = None
        archive_preflight_issue = False
        for source in sources:
            ensure_active(stopped)
            label = SOURCE_LABELS[source]
            key = None
            if source == "sam":
                try:
                    record = vault.load("sam")
                    state, detail = sam_renewal_status(record, clock().astimezone(timezone.utc).date())
                except (OSError, ValueError, TypeError):
                    state, detail = "invalid", "SAM.gov protected record unavailable; reconnect in Accounts."
                if state in ("missing", "invalid", "due"):
                    if profile or starter or state != "missing":
                        stage(source, "Skipped", label, detail)
                        notes.append(detail)
                        if starter or state != "missing":
                            outcomes.append(dict(source=source, status="Skipped", detail=detail,
                                                 found=0, saved=0))
                    continue
                key = record["key"]
                if state in ("unknown", "warning"):
                    notes.append(detail)
            now = clock()
            selection = None
            starter_public = starter and source in PUBLIC_SOURCES
            starter_sam = starter and source == "sam"
            if (starter_public or starter_sam) and profile and not profile["hours_per_week"]:
                stage(source, "Skipped", label, "Current search preferences exclude this search.")
                notes.append(label + " skipped under current search preferences.")
                continue
            if profile and not (starter_public or starter_sam):
                plan = build_plan(profile, capability, now=now, halted=False)
                choices = [r for r in plan["options"] if r["source"] == source and r["state"] == READY]
                if not choices:
                    stage(source, "Skipped", label, "Current search preferences exclude this search.")
                    notes.append(label + " skipped under current search preferences.")
                    continue
                selection = choices[(period // len(SERVICES)) % len(choices)]["option_id"]
            if archive_hold:
                detail = "Search skipped this cycle. " + archive_hold
                stage(source, "Skipped", label, detail)
                outcomes.append(dict(source=source, status="Skipped", detail=detail, found=0, saved=0))
                continue
            # Check before using provider quota. Do not remove pinned observations
            # or receipts to make room, and keep the transactional write check.
            receipt_required = profile is not None and not (starter_public or starter_sam)
            receipt_hold = None
            capacity_warning = ""
            try:
                with LeadStore(path) as store:
                    capacity = store.capacity_status(requires_receipt=receipt_required, halted=stopped())
                archive_hold, receipt_hold, capacity_warning = capacity_messages(capacity)
            except PermissionError:
                raise
            except (sqlite3.Error, OSError, ValueError, TypeError, KeyError):
                archive_hold = CAPACITY_UNAVAILABLE
            ensure_active(stopped)
            hold = archive_hold or receipt_hold
            if hold:
                archive_preflight_issue = True
                detail = "Search not attempted. " + hold
                stage(source, "Needs attention", label, detail)
                outcomes.append(dict(source=source, status="Skipped", detail=detail, found=0, saved=0))
                continue
            stage(source, "Engaged", label, "Searching the public source.")
            progress("Searching " + label)
            try:
                if starter_public:
                    report = starter_fetch(source, now, stopped, prefixes=profile["cpv"] if profile else ())
                elif starter_sam:
                    report = search_sam_starter(now, stopped, key, keywords=profile["keywords"] if profile else ())
                elif profile:
                    report = execute_discovery(plan, selection, profile, now=now, approved=True,
                                               halt_check=stopped, api_key=key)
                else:
                    report = default_search(source, term, now, stopped, key)
            except Exception as error:
                ensure_active(stopped)
                detail = source_failure_detail(error)
                stage(source, "Needs attention", label, detail)
                outcomes.append(dict(source=source, status="Unavailable", detail=detail, found=0, saved=0))
                continue
            ensure_active(stopped)
            receipt = (dict(plan=plan, profile=profile, option_id=selection, started_at=now,
                            task_id=uuid4().hex) if profile and not (starter_public or starter_sam) else None)
            rejection = None
            try:
                fmt = report.get("format") if isinstance(report, dict) else None
                if type(fmt) is not str or fmt not in SOURCES or SOURCES[fmt][0] != source:
                    raise ValueError("Unexpected source report.")
                with LeadStore(path) as store:
                    saved, batch = store.record(report, now=clock(), halted=False, halt_check=stopped,
                                                discovery=receipt, with_observations=True)
                    observations.update(batch)
            except PermissionError:
                raise
            except ArchiveCapacityError:
                archive_hold = "The local search archive has reached its storage limit."
            except (sqlite3.Error, OSError):
                archive_hold = "Scout could not write to the local search archive. Check disk space and file access."
            except (ValueError, TypeError, KeyError):
                rejection = "The source results could not be verified for storage."
            ensure_active(stopped)
            if archive_hold or rejection:
                detail = archive_hold or rejection
                stage(source, "Needs attention", label, detail)
                outcomes.append(dict(source=source, status="Not saved", detail=detail, found=0, saved=0))
                continue
            write_activity([finding_row(source, label, lead) for lead in report["leads"]])
            detail = source_coverage_detail(source, report, saved)
            if capacity_warning:
                detail += " " + capacity_warning
            stage(source, "Completed", label, detail)
            outcomes.append(dict(source=source, status="Searched", found=report["returned"],
                                 saved=saved, detail=detail))
        ensure_active(stopped)
        progress("Checking source holds and compiling the review brief")
        stage("brief", "Engaged", "Compile review shortlist")
        shortlist_issue = None
        try:
            rows, scope = compile_brief(path, profile, bank, clock(), stopped,
                                        observations=observations, with_scope=True)
            coverage = review_scope_text(scope, rows, outcomes)
        except PermissionError:
            raise
        except (sqlite3.Error, OSError, ValueError, LookupError, TypeError, RecursionError):
            rows = []
            scope = None
            shortlist_issue = "Scout could not verify the saved shortlist for this cycle."
        ensure_active(stopped)
        if shortlist_issue:
            notes.append(shortlist_issue)
            stage("brief", "Needs attention", "Compile review shortlist", shortlist_issue)
        else:
            stage("brief", "Completed", "Compile review shortlist", f"{len(rows)} leads shortlisted for review. {coverage}")
        progress("Processing and checking local work files")
        stage("files", "Engaged", "Process local work files")
        jobs = run_files(directory, stopped, report=stages)
        file_note = jobs.get("issue") or ("Inbox exceeds 128 entries." if jobs["full"] else
                    f"{jobs['produced']} produced · {jobs['existing']} already complete · {jobs['held']} need attention.")
        stage("files", "Needs attention" if jobs.get("issue") or jobs["held"] or jobs["full"] else "Completed",
              "Process local work files", file_note)
        if jobs.get("issue"):
            notes.append(jobs["issue"])
        if jobs["full"]:
            notes.append("Move completed files out of Scout Inbox to reduce it to 128 entries.")
        if jobs["held"]:
            notes.append("Review held inputs in Reports → Work files.")
        succeeded = sum(s["status"] == "Searched" for s in outcomes)
        research_issue = shortlist_issue or (not succeeded and (archive_preflight_issue or any(s["status"] == "Not saved" for s in outcomes)))
        status = ("Research needs attention" if research_issue else
                  "No sources enabled" if not outcomes else "Sources unavailable" if not succeeded
                  else "Partial coverage" if succeeded < len(outcomes) else "Completed")
        brief = dict(format="nexus-engagement-brief-v1", cycle_id=task, finished=clock().isoformat(), status=status,
                     sources=outcomes, jobs=jobs, notes=notes, shortlist=rows,
                     shortlist_available=shortlist_issue is None, external_actions=0)
        if scope is not None:
            brief["shortlist_scope"] = scope
        recovery.settle()
        report_digest = recovery.publish(lambda check: CycleHistory(event.db).publish(directory, brief, check))
        recovery.record("failed" if research_issue or (outcomes and not succeeded) else "succeeded")
        return brief
    except Exception as error:
        recovery.fail(error)
        raise
    finally:
        event.close()


def shortlist_summary(brief):
    rows = brief.get("shortlist")
    if (brief.get("shortlist_available", True) is not True or type(rows) is not list
            or len(rows) > SHORTLIST_LIMIT):
        return "Shortlist unavailable"
    result = f"Shortlisted {len(rows)}"
    if rows:
        states = [observation_state(row) if type(row) is dict else None for row in rows]
        if None in states:
            return result + " · cycle match unknown"
        result += f" · {states.count(True)} returned this cycle · {states.count(False)} archive only"
    if "shortlist_scope" in brief:
        try:
            result += "\n" + review_scope_text(brief["shortlist_scope"], rows, brief.get("sources"))
        except ValueError:
            return f"Shortlisted {len(rows)} · Review counts unavailable"
    return result


def brief_text(brief):
    lines = [brief["status"] + "  ·  " + brief["finished"][:16].replace("T", " ") + " UTC"]
    for item in brief["sources"]:
        text = (item.get("detail", f"{item['found']} notices, {item['saved']} observations saved")
                if item["status"] == "Searched" else item.get("detail", "unavailable this cycle"))
        lines.append(SOURCE_LABELS[item["source"]] + " — " + text)
    jobs = brief["jobs"]
    lines.append(f"Local work files: {jobs['produced']} produced, {jobs['existing']} already complete, {jobs['held']} need review.")
    lines.extend(brief["notes"])
    lines.append(shortlist_summary(brief))
    for row in brief["shortlist"]:
        lines.extend(("", row["title"], SOURCE_LABELS[row["source"]] + " · " + row["review"].replace("_"," ").lower(),
                      observation_label(row), row["next_step"], row["url"]))
    return "\n".join(lines)
