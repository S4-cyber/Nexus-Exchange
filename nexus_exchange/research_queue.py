"""Translate fixed Scout holds into ordered local review work, never dispatch."""
import re

# Ordering is deliberate. Check the notice before spending time estimating a deal.
RULES = (
    ("AWARD_HISTORY", "Use this award only to research the contractor. Find a separate open notice.",
     "CONTRACTOR_INTELLIGENCE_ONLY HISTORICAL_AWARD_NOT_SOLICITATION AWARD_OR_CONTRACT_EVENT_PRESENT"),
    ("CHECK_LATEST", "Open the newest saved observation for this release. This copy has been superseded.",
     "SUPERSEDED_ARCHIVE_OBSERVATION"),
    ("CHECK_NOTICE_TYPE", "Verify the notice type. Find a separate open solicitation before assessing a bid.",
     "NOT_SOLICITATION NOT_SUPPORTED_COMPETITION NOT_SUPPORTED_TENDER_EVENT"),
    ("CHECK_CLOSURE", "Check the issuer’s current open status and any reopening or extension. Keep this record on hold.",
     "NOT_OPEN "
     "DEADLINE_PASSED REPORTED_DEADLINE_PASSED REPORTED_DEADLINE_DATE_PASSED_OR_TODAY "
     "DEADLINE_DATE_PASSED_OR_TODAY REPORTED_DEADLINE_PASSED_OR_TODAY"),
    ("REFRESH_NOTICE", "Compare the original notice and amendments with a fresh, complete source record.",
     "STALE_OBSERVATION FUTURE_OBSERVATION OBSERVATION_STALE OBSERVATION_IN_FUTURE "
     "DATASET_STALE DATASET_TIMESTAMP_IN_FUTURE AMBIGUOUS_LATEST_RELEASE SUPERSEDED_WITHIN_COLLECTED_WINDOW "
     "COLLECTION_WINDOW_INCOMPLETE UK_RELEASE_STATUS_CONFLICT_IN_ARCHIVE "
     "UK_PROCESS_IDENTITY_CONFLICT_IN_ARCHIVE AMBIGUOUS_UK_EVENT_IN_ARCHIVE "
     "LATER_UK_EVENT_IN_ARCHIVE DATASET_FRESHNESS_UNVERIFIED FUTURE_RELEASE FUTURE_POSTED_DATE "
     "FUTURE_PUBLICATION PUBLICATION_OUTSIDE_WINDOW ACTIVE_STATUS_UNCONFIRMED"),
    ("VERIFY_DEADLINE", "Confirm the exact closing date, local time, time zone and applicable lot.",
     "MISSING_DEADLINE DEADLINE_UNVERIFIED DEADLINE_DATE_UNVERIFIED REPORTED_DEADLINE_UNVERIFIED "
     "EXACT_LOT_DEADLINE_UNVERIFIED EXACT_DEADLINE_TIMEZONE_UNVERIFIED"),
    ("VERIFY_ORIGINAL", "Match the issuer, notice ID and latest version to the original posting.",
     "CURRENT_NOTICE_VERSION_UNVERIFIED CURRENT_NOTICE_STATE_UNVERIFIED CURRENT_TENDER_STATE_UNVERIFIED "
     "DIRECT_NOTICE_LINK_UNVERIFIED HISTORICAL_OBSERVATION_REVALIDATION_REQUIRED "
     "POSTED_DATE_UNVERIFIED PUBLICATION_DATE_UNVERIFIED TENDER_TITLE_UNVERIFIED "
     "NOTICE_TYPE_REQUIRES_REVIEW COMPLETE_PROCESS_HISTORY_UNVERIFIED"),
    ("CHECK_ELIGIBILITY", "Check entity, license and set-aside requirements against current records.",
     "ELIGIBILITY_UNVERIFIED CLASSIFICATION_MISMATCH CLASSIFICATION_UNVERIFIED "
     "CPV_CLASSIFICATION_UNVERIFIED REQUESTED_CPV_PREFIX_NOT_REPORTED"),
    ("CHECK_SCOPE", "Compare required deliverables, capacity and permitted subcontracting with the notice.",
     "REQUIREMENTS_UNVERIFIED DELIVERY_CAPABILITY_UNVERIFIED"),
    ("CHECK_COSTS", "Verify amount, currency, payment milestones and cash required before payment.",
     "MISSING_VALUE INVALID_VALUE COMPENSATION_UNVERIFIED CASH_EXPOSURE_UNKNOWN EXPOSURE_EXCEEDS_BUDGET"),
    ("OWNER_REVIEW", "Keep any proposed action pending separate owner review.", "OWNER_APPROVAL_REQUIRED"),
)
# Match only within the selected task, in explicit priority order.
SPECIFIC = (
    ("UK_PROCESS_IDENTITY_CONFLICT_IN_ARCHIVE",
     "Resolve the conflicting process IDs against the issuer’s release history before using this notice."),
    ("UK_RELEASE_STATUS_CONFLICT_IN_ARCHIVE",
     "Compare the conflicting release statuses with the issuer’s latest amendment or cancellation."),
    ("COLLECTION_WINDOW_INCOMPLETE",
     "The collected release history is incomplete. Check the issuer’s full record for later changes."),
    ("DATASET_STALE", "Check the newest dataset and compare this notice with the current tender page."),
    ("DATASET_TIMESTAMP_IN_FUTURE", "Check the dataset timestamp and local clock before relying on this record."),
    ("DATASET_FRESHNESS_UNVERIFIED", "Verify when the dataset was published and check for a newer snapshot."),
    ("EXACT_LOT_DEADLINE_UNVERIFIED", "Confirm the closing date, time and time zone for each lot in the notice."),
    ("EXACT_DEADLINE_TIMEZONE_UNVERIFIED", "Check the closing date, time and time zone on the original tender page."),
)
TERMINAL = frozenset({"AWARD_HISTORY", "CHECK_LATEST", "CHECK_NOTICE_TYPE", "CHECK_CLOSURE"})
_GROUPS = tuple((name, text, frozenset(codes.split())) for name, text, codes in RULES)
KNOWN = frozenset().union(*(codes for _, _, codes in _GROUPS))


def research_queue(blockers):
    """Produce fixed text only. Existing eligibility, permissions and blockers stay unchanged."""
    if (type(blockers) not in (tuple, list) or len(blockers) > 80 or
            any(type(code) is not str or not re.fullmatch("[A-Z][A-Z0-9_]{0,95}", code)
                for code in blockers)):
        raise ValueError("invalid research reasons")
    reasons = set(blockers)
    tasks = []
    for name, instruction, codes in _GROUPS:
        matched = sorted(reasons.intersection(codes))
        if matched:
            text = next((text for code, text in SPECIFIC if code in matched), instruction)
            tasks.append(dict(task=name, instruction=text, reasons=matched))
            if name in TERMINAL:
                return tasks
    if reasons - KNOWN:
        tasks.insert(0, dict(task="MANUAL_REVIEW", instruction="Resolve uncategorized holds manually.",
                             reasons=sorted(reasons - KNOWN)))
    if not tasks:
        tasks.append(dict(task="VERIFY_ORIGINAL", instruction="Confirm the original notice and current terms.",
                          reasons=[]))
    return tasks


def next_check(blockers):
    """Show the same first instruction in live results and saved detail views."""
    return "Next check — " + research_queue(blockers)[0]["instruction"]
