"""Bounded local Atlas manifest review; source assertions never grant authority."""
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json

from .atlas import Candidate, Counterparty, normalize_party, qualify_suppliers
from .governor import Action, decide
from .scout import Opportunity, normalize

FORMAT = "nexus-atlas-review-v1"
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


def review_manifest(raw, *, now, halted=None):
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
    if (type(manifest) is not dict or set(manifest) != _FIELDS
            or manifest["format"] != FORMAT):
        raise ValueError("INVALID_ATLAS_MANIFEST")
    opportunity = normalize(manifest["opportunity"])
    rows = qualify_suppliers(opportunity, manifest["buyer"], manifest["suppliers"],
                            classifications=manifest["classifications"], region=manifest["region"],
                            now=now, halted=halted)
    buyer = rows[0].buyer if rows else normalize_party(manifest["buyer"])
    codes = tuple(sorted((item["scheme"], item["code"]) for item in manifest["classifications"]))
    return AtlasReview(sha256(raw).hexdigest(), now.astimezone(timezone.utc), opportunity,
                       buyer, codes, manifest["region"], rows)
