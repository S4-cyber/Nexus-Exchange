"""Read-only Scout provenance for a fresh Council inspection.

No excerpt, title, model output or user-supplied instruction enters this view.
Digests link local observations. They do not authenticate a publisher.
"""
import re

from .checklist_store import context_for
from .council_audit import validate_snapshot
from .lead_store import SOURCES, _digest, _hashes, _json, _notice_identity
from .owner_profile import BLOCKED_REASONS
from .research_queue import TERMINAL, research_queue
from .scout import _opportunity_key, _timestamp

_FALSE = frozenset({"external_authority", "execution_eligible", "release_eligible",
                    "commercial_facts_verified", "independently_verified", "dispatch_enabled"})
_FIELDS = _FALSE | {"format", "snapshot", "task_id", "notice_id", "source_url",
                    "ocid", "release_date", "blockers", "page_sha256", "collection_truncated", "review_sha256"}
_REQUIRED = {"CASH_EXPOSURE_UNKNOWN", "OWNER_APPROVAL_REQUIRED",
             "HISTORICAL_OBSERVATION_REVALIDATION_REQUIRED"}


def build_evidence(snapshot, lead):
    """Called inside the same read transaction that resolved this exact plan."""
    if context_for(lead) != snapshot["context"]:
        raise ValueError("Scout observation outside Council scope")
    result = dict.fromkeys(_FALSE, False)
    result.update(format="nexus-council-scout-evidence-v1", task_id=snapshot["task_id"],
                  snapshot=snapshot, notice_id=lead["notice_id"], source_url=lead["source_url"],
                  ocid=lead["ocid"], release_date=lead["release_date"],
                  blockers=list(lead["blockers"]), page_sha256=list(lead["page_sha256"]),
                  collection_truncated=lead["collection_truncated"])
    result["review_sha256"] = _digest(_json(result))
    return validate_evidence(result)


def validate_evidence(report):
    if (type(report) is not dict or set(report) != _FIELDS
            or report["format"] != "nexus-council-scout-evidence-v1"
            or any(report[key] is not False for key in _FALSE)
            or type(report["collection_truncated"]) is not bool):
        raise ValueError("invalid Scout inspection boundary")
    snapshot = report["snapshot"]
    validate_snapshot(snapshot)
    context = snapshot["context"]
    source = context["source"]
    notice = report["notice_id"]
    link = next(make_url for provider, make_url in SOURCES.values() if source == provider)
    if (report["task_id"] != snapshot["task_id"] or type(notice) is not str
            or type(report["source_url"]) is not str or link(notice) != report["source_url"]
            or _opportunity_key(source, _notice_identity(source, notice)) != context["lead_key"]):
        raise ValueError("Scout identity does not match Council observation")
    ocid, released = report["ocid"], report["release_date"]
    if source in ("uk_tender", "uk_contracts"):
        if (type(ocid) is not str or not re.fullmatch("ocds-[A-Za-z0-9-]{1,240}", ocid)
                or type(released) is not str or _timestamp(released).isoformat() != released):
            raise ValueError("invalid archived UK release")
    elif ocid is not None or released is not None:
        raise ValueError("unexpected UK release fields")
    _hashes(report["page_sha256"])
    # The Council snapshot starts with the ordered archive blockers. Do not
    # classify model, reference or assumption reasons as provider statements.
    holds = report["blockers"]
    reasons = snapshot["reasons"]
    if (type(holds) is not list or not 1 <= len(holds) <= 80
            or any(type(code) is not str for code in holds)
            or not _REQUIRED.issubset(holds)
            or holds != list(reasons[:len(holds)])
            or BLOCKED_REASONS.intersection(reasons).difference(holds)
            or not set(holds[holds.index("HISTORICAL_OBSERVATION_REVALIDATION_REQUIRED")+1:]) <= BLOCKED_REASONS
            or (source == "usaspending" and "HISTORICAL_AWARD_NOT_SOLICITATION" not in holds)
            or (report["collection_truncated"] and snapshot["source_hold"] is None)):
        raise ValueError("inconsistent Scout holds")
    if report["review_sha256"] != _digest(_json({k: v for k, v in report.items() if k != "review_sha256"})):
        raise ValueError("Scout evidence fingerprint mismatch")
    return report


def evidence_text(report):
    validate_evidence(report)
    snap = report["snapshot"]
    ctx = snap["context"]
    first = research_queue(report["blockers"])[0]
    instruction = first["instruction"]
    if first["task"] not in TERMINAL:
        if snap["source_hold"] == "SOURCE_NOT_SELECTED":
            instruction = "Review source preferences. This provider is outside the selected profile."
        elif report["collection_truncated"]:
            instruction = "Check for missing results before relying on this collection."
    check = "Next check — " + instruction
    coverage = "No truncation reported. Completeness unverified."
    if report["collection_truncated"]:
        coverage = "Collection truncated. Review the original source for missing results."
    release = []
    if report["ocid"] is not None:
        release = ["Process ID: " + report["ocid"], "Release UTC: " + report["release_date"]]
    return "\n".join([
        "SCOUT EVIDENCE — HISTORICAL ONLY · NO COMMERCIAL AUTHORITY",
        check,
        "Council source hold: " + (snap["source_hold"] or "None recorded. This is not clearance."),
        coverage,
        "Scout holds: " + ", ".join(report["blockers"]),
        "",
        "Source: " + ctx["source"] + " · Notice: " + report["notice_id"],
        *release, report["source_url"],
        "Collected UTC: " + ctx["retrieved_at"],
        "Evaluated UTC: " + snap["evaluated_at"],
        "Collection page fingerprints, in order (source bytes not rechecked):",
        *(f"{i}. {digest}" for i, digest in enumerate(report["page_sha256"], 1)),
        "Observation: " + ctx["observation_sha256"],
        "Declared profile: " + ctx["profile_revision"],
        "Saved plan: " + snap["plan_id"],
        "Council snapshot: " + snap["snapshot_sha256"],
        "Local review: " + report["review_sha256"],
    ])
