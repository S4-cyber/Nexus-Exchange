"""Deterministic offline screening; never grants commercial authority."""
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from urllib.parse import urlsplit
from .scout import Opportunity

@dataclass(frozen=True, slots=True)
class Screening:
    eligible_for_review: bool
    reasons: tuple[str, ...]

def screen(opportunity, *, now, max_age=timedelta(hours=24)):
    if type(opportunity) is not Opportunity:
        raise ValueError("normalized opportunity required")
    if type(now) is not datetime or now.utcoffset() is None:
        raise ValueError("aware evaluation time required")
    if type(max_age) is not timedelta or max_age <= timedelta(0):
        raise ValueError("positive freshness window required")
    now = now.astimezone(timezone.utc)
    reasons = []
    # Award observations describe awarded spending, not open solicitations.
    # A populated amount or deadline must not lift this source hold.
    # Inspect the declared hostname too: a conflicting source label must
    # not erase an award hold. Neither indicator authenticates provenance.
    source = opportunity.source.casefold().rstrip(".")
    host = (urlsplit(opportunity.source_url).hostname or "").rstrip(".")
    if (source in {"usaspending", "usaspending.gov", "www.usaspending.gov"}
            or host == "usaspending.gov" or host.endswith(".usaspending.gov")):
        reasons.append("CONTRACTOR_INTELLIGENCE_ONLY")
    if opportunity.retrieved_at > now:
        reasons.append("FUTURE_OBSERVATION")
    elif now - opportunity.retrieved_at > max_age:
        reasons.append("STALE_OBSERVATION")
    if opportunity.deadline is None:
        reasons.append("MISSING_DEADLINE")
    elif opportunity.deadline <= now:
        reasons.append("DEADLINE_PASSED")
    if opportunity.amount is None or opportunity.currency is None:
        reasons.append("MISSING_VALUE")
    elif not opportunity.amount.is_finite() or opportunity.amount <= 0:
        reasons.append("INVALID_VALUE")
    return Screening(not reasons, tuple(reasons))
