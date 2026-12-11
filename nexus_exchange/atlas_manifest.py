"""Bounded local Atlas manifest review; source assertions never grant authority."""
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from hashlib import sha256
import json
import re

from .atlas import Candidate, Counterparty, normalize_party, qualify_suppliers
from .governor import Action, decide
from .scout import Opportunity, normalize

FORMAT = "nexus-atlas-review-v1"
SCOUT_FORMAT = "nexus-atlas-scout-declarations-v1"
MAX_BYTES = 256 * 1024
_FIELDS = {"format", "opportunity", "buyer", "suppliers", "classifications", "region"}


@dataclass(frozen=True, slots=True)
class AtlasReview:
    manifest_sha256: str
    evaluated_at: datetime
    opportunity: Opportunity
    buyer: Counterparty
    classifications: tuple[tuple[str, str], ...]
    region: str
    rows: tuple[Candidate, ...]
    independently_verified: bool = False
    external_authority: bool = False
    scout_observation_sha256: str | None = None
    scout_blockers: tuple[str, ...] = ()


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate member")
        result[key] = value
    return result


def _number(token):
    # All numeric declarations (including amounts) must be decimal text.
    raise ValueError("numeric JSON token not permitted")


def _scout_observation(scope, lookup, now):
    """Resolve the exact displayed lead in the trusted local archive projection."""
    if (type(scope) is not tuple or len(scope) != 3 or not callable(lookup)
            or any(type(value) is not str for value in scope)):
        raise ValueError("INVALID_ATLAS_SCOUT_SCOPE")
    source, key, digest = scope
    if (source not in {"sam", "ted", "uk_tender", "uk_contracts", "canada", "usaspending"}
            or not re.fullmatch("[0-9a-f]{64}", key)
            or not re.fullmatch("[0-9a-f]{64}", digest)):
        raise ValueError("INVALID_ATLAS_SCOUT_SCOPE")
    report = lookup(source, key, now)
    if (type(report) is not dict or report.get("format") != "nexus-scout-history-v1"
            or report.get("matched") != 1 or report.get("returned") != 1
            or report.get("truncated") is not False
            or type(report.get("leads")) is not list or len(report["leads"]) != 1):
        raise ValueError("ATLAS_SCOUT_OBSERVATION_MISSING")
    row = report["leads"][0]
    if (type(row) is not dict or (row.get("source"), row.get("key"),
            row.get("observation_sha256")) != scope
            or row.get("research_candidate") is not False
            or row.get("execution_eligible") is not False
            or row.get("external_authority") is not False
            or row.get("cash_exposure") is not None):
        raise ValueError("ATLAS_SCOUT_OBSERVATION_CHANGED")
    blockers = row.get("blockers")
    if (type(blockers) is not list or not 1 <= len(blockers) <= 128
            or any(type(code) is not str or not re.fullmatch("[A-Z][A-Z0-9_]{0,95}", code)
                   for code in blockers)):
        raise ValueError("INVALID_ATLAS_SCOUT_BLOCKERS")
    identity = row.get("notice_id")
    if type(identity) is not str:
        raise ValueError("INVALID_ATLAS_SCOUT_IDENTITY")
    if source == "ted":
        if not re.fullmatch(r"[0-9]{1,12}-[0-9]{4}", identity):
            raise ValueError("INVALID_ATLAS_SCOUT_IDENTITY")
        sequence, year = identity.split("-")
        identity = str(int(sequence)) + "-" + year
    elif source in ("sam", "canada"):
        identity = identity.casefold()
    # Scout's archive deliberately carries no verified opportunity value.
    # Never fill this gap using a declaration, supplier capacity or award total.
    opportunity = normalize(dict(source=source, external_id=identity,
        title=row.get("title"), source_url=row.get("source_url"),
        retrieved_at=row.get("retrieved_at"), deadline=row.get("deadline"),
        currency=None, amount=None))
    if opportunity.key != key:
        raise ValueError("INVALID_ATLAS_SCOUT_IDENTITY")
    return opportunity, tuple(blockers)


def review_manifest(raw, *, now, halted=None, scout_scope=None, lookup=None):
    """Evaluate explicit declarations, with exact byte provenance, offline only."""
    decision = decide(Action.EVALUATE, halted=halted)
    if not decision.allowed:
        raise PermissionError(decision.reason)
    if type(raw) is not bytes or not 1 <= len(raw) <= MAX_BYTES:
        raise ValueError("ATLAS_MANIFEST_SIZE_OR_TYPE")
    try:
        manifest = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs,
                              parse_int=_number, parse_float=_number, parse_constant=_number)
    except (ValueError, RecursionError):
        raise ValueError("INVALID_ATLAS_JSON") from None
    bound = scout_scope is not None
    fields = _FIELDS - {"opportunity"} if bound else _FIELDS
    if (type(manifest) is not dict or set(manifest) != fields
            or manifest["format"] != (SCOUT_FORMAT if bound else FORMAT)
            or (not bound and lookup is not None)):
        raise ValueError("INVALID_ATLAS_MANIFEST")
    if type(now) is not datetime or now.utcoffset() is None:
        raise ValueError("aware evaluation time required")
    blockers = ()
    if bound:
        opportunity, blockers = _scout_observation(scout_scope, lookup, now)
    else:
        opportunity = normalize(manifest["opportunity"])
    rows = qualify_suppliers(opportunity, manifest["buyer"], manifest["suppliers"],
                            classifications=manifest["classifications"], region=manifest["region"],
                            now=now, halted=halted)
    buyer = rows[0].buyer if rows else normalize_party(manifest["buyer"])
    codes = tuple(sorted((item["scheme"], item["code"]) for item in manifest["classifications"]))
    if bound:
        if _scout_observation(scout_scope, lookup, now) != (opportunity, blockers):
            raise ValueError("ATLAS_SCOUT_OBSERVATION_CHANGED")
        # A historical pin is not independent evidence. Keep all candidates held
        # and retain source-specific blockers even when no supplier rows exist.
        rows = tuple(sorted((replace(row, eligible_for_review=False,
            reasons=tuple(dict.fromkeys((*row.reasons, "SCOUT_SCOPE_NOT_VERIFIED",
                *("SCOUT_" + code for code in blockers))))) for row in rows),
            key=lambda row: row.supplier.key))
    return AtlasReview(sha256(raw).hexdigest(), now.astimezone(timezone.utc), opportunity,
                       buyer, codes, manifest["region"], rows,
                       scout_observation_sha256=scout_scope[2] if bound else None,
                       scout_blockers=blockers)
