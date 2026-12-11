"""Read-only, minimal organizational claims from selected compiled snapshots."""
from dataclasses import dataclass, field, replace
from datetime import datetime
from hashlib import sha256
import json
import re

from .atlas import normalize_party, qualify_suppliers
from .governor import Action, decide
from .local_import import _parse_manifest
from .ocds_snapshots import select_snapshots
from .opportunity_archive import OpportunityArchive
from .pipeline import evaluate_snapshots
from .scout import _text

MAX_PARTIES = 100


@dataclass(frozen=True, slots=True)
class PartyClaim:
    organization_key: str
    scheme: str
    role: str


@dataclass(frozen=True, slots=True)
class OrganizationReview:
    opportunity_key: str
    release_key: str
    manifest_sha256: str
    source_url: str
    retrieved_at: datetime
    published_at: datetime
    claims: tuple[PartyClaim, ...]
    holds: tuple[str, ...]
    independently_verified: bool = False
    external_authority: bool = False
    archive_observation_sha256: str | None = None


def _canonical(value, limit):
    if _text(value, limit) != value:
        raise ValueError("noncanonical party text")
    return value


def _claims(release):
    parties = release.get("parties", [])
    if type(parties) is not list or len(parties) > MAX_PARTIES:
        raise ValueError("invalid or oversized party list")
    buyer = release.get("buyer")
    buyer_id = None
    if buyer is not None:
        if type(buyer) is not dict:
            raise ValueError("invalid buyer reference")
        buyer_id = _canonical(buyer.get("id"), 256)
    claims = []
    seen_ids = set()
    seen_keys = set()
    holds = {"SOURCE_ASSERTED_ORGANIZATIONS_ONLY"}
    for party in parties:
        if type(party) is not dict:
            raise ValueError("invalid party")
        local_id = _canonical(party.get("id"), 256)
        if local_id in seen_ids:
            raise ValueError("duplicate party reference")
        seen_ids.add(local_id)
        roles = party.get("roles", [])
        if type(roles) is not list or len(roles) > 32:
            raise ValueError("invalid party roles")
        roles = tuple(_canonical(role, 64) for role in roles)
        if len(set(roles)) != len(roles):
            raise ValueError("duplicate party role")
        if local_id == buyer_id and "buyer" in roles:
            role = "buyer"
            if "supplier" in roles:
                holds.add("BUYER_SUPPLIER_ROLE_CONFLICT")
        elif "supplier" in roles and "buyer" not in roles and local_id != buyer_id:
            role = "supplier"
        else:
            continue
        identity = party.get("identifier")
        if identity is None:
            holds.add("PARTY_REGISTRY_ID_MISSING")
            continue
        if type(identity) is not dict:
            raise ValueError("invalid party identifier")
        if identity.get("scheme") is None or identity.get("id") is None:
            holds.add("PARTY_REGISTRY_ID_MISSING")
            continue
        scheme = _canonical(identity["scheme"], 64)
        identifier = _canonical(identity["id"], 128)
        if not re.fullmatch("[A-Z0-9][A-Z0-9_-]{0,63}", scheme):
            raise ValueError("invalid party registry scheme")
        key = sha256(json.dumps([scheme, identifier], ensure_ascii=True,
                                separators=(",", ":")).encode()).hexdigest()
        if key in seen_keys:
            raise ValueError("ambiguous registry identity")
        seen_keys.add(key)
        claims.append(PartyClaim(key, scheme, role))
    if not any(claim.role == "buyer" for claim in claims):
        holds.add("BUYER_LINK_MISSING")
    if not any(claim.role == "supplier" for claim in claims):
        holds.add("SUPPLIER_DECLARATION_MISSING")
    return tuple(sorted(claims, key=lambda claim: (claim.role, claim.organization_key))), tuple(sorted(holds))


def inspect_organizations(raw, *, now, halted=None):
    """Project exact manifest bytes; no file/network I/O, persistence or authority."""
    return tuple(row for row, _ in _project(raw, now=now, halted=halted))


def inspect_archived_organizations(raw, *, opportunity_key, archive, now, halted=None):
    """Match one selected compiled observation to its latest saved normalized row.

    Party claims themselves were not archived. No raw document authentication,
    process-wide currency, independent identity verification or authority follows.
    """
    for action in (Action.RESEARCH_LOCAL, Action.EVALUATE):
        decision = decide(action, halted=halted)
        if not decision.allowed:
            raise PermissionError(decision.reason)
    if (type(opportunity_key) is not str
            or not re.fullmatch("[0-9a-f]{64}", opportunity_key)
            or type(archive) is not OpportunityArchive):
        raise ValueError("INVALID_COMPILED_ARCHIVE_SCOPE")
    matches = [(row, observation) for row, observation in
               _project(raw, now=now, halted=halted)
               if row.opportunity_key == opportunity_key]
    if len(matches) != 1:
        raise ValueError("COMPILED_OBSERVATION_NOT_IN_MANIFEST")
    row, observation = matches[0]
    digest = archive.match_latest_observation(observation, now=now)
    return replace(row, archive_observation_sha256=digest,
                   holds=tuple(sorted(set(row.holds) | {"PARTY_CLAIMS_NOT_ARCHIVED"})))


def inspect_archived_organization_batch(raw, *, archive, now, halted=None):
    """Match every projected release in one manifest; no partial success.

    Use an existing trusted read-only archive transaction at the file boundary.
    As with single-release matching, this does not authenticate party claims.
    """
    for action in (Action.RESEARCH_LOCAL, Action.EVALUATE):
        decision = decide(action, halted=halted)
        if not decision.allowed:
            raise PermissionError(decision.reason)
    if type(archive) is not OpportunityArchive:
        raise ValueError("INVALID_COMPILED_ARCHIVE_SCOPE")
    projected = _project(raw, now=now, halted=halted)
    if not projected:
        raise ValueError("COMPILED_OBSERVATION_NOT_IN_MANIFEST")
    return tuple(replace(row,
        archive_observation_sha256=archive.match_latest_observation(observation, now=now),
        holds=tuple(sorted(set(row.holds) | {"PARTY_CLAIMS_NOT_ARCHIVED"})))
        for row, observation in projected)


def _project(raw, *, now, halted):
    for action in (Action.RESEARCH_LOCAL, Action.EVALUATE):
        decision = decide(action, halted=halted)
        if not decision.allowed:
            raise PermissionError(decision.reason)
    if type(now) is not datetime or now.utcoffset() is None:
        raise ValueError("aware evaluation time required")
    publisher, source_url, retrieved, releases = _parse_manifest(raw, now)
    reviews = evaluate_snapshots(publisher, releases, source_url, retrieved.isoformat(),
                                 now=now, halted=halted)
    snapshots = select_snapshots(publisher, releases)
    digest = sha256(raw).hexdigest()
    results = []
    for release, review in zip(snapshots, reviews, strict=True):
        claims, holds = _claims(release)
        holds = tuple(sorted(set(holds) | {"OPPORTUNITY_" + reason for reason in review.screening.reasons}))
        observation = review.observation
        results.append((OrganizationReview(observation.opportunity.key, observation.release_key,
            digest, source_url, retrieved, observation.published_at, claims, holds), observation))
    return tuple(results)


@dataclass(frozen=True, slots=True)
class CorrelatedSupplier:
    organization_key: str
    supplier_role_asserted: bool
    holds: tuple[str, ...]
    eligible_for_review: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True)
class OrganizationQualification:
    evidence: OrganizationReview
    buyer_key: str
    buyer_role_asserted: bool
    suppliers: tuple[CorrelatedSupplier, ...]
    independently_verified: bool = field(default=False, init=False)
    external_authority: bool = field(default=False, init=False)


def correlate_archived_declarations(raw, *, opportunity_key, archive, buyer_raw,
                                    supplier_raws, classifications, region, now,
                                    halted=None):
    """Compare exact roles and identities with separately supplied Atlas declarations.

    Only the normalized tender observation is archive-matched. Role overlap is
    not independent corroboration; absence is not proof of ineligibility.
    No profile/contact retention, network access, writes or authority.
    """
    for action in (Action.RESEARCH_LOCAL, Action.EVALUATE):
        decision = decide(action, halted=halted)
        if not decision.allowed:
            raise PermissionError(decision.reason)
    if (type(opportunity_key) is not str
            or not re.fullmatch("[0-9a-f]{64}", opportunity_key)
            or type(archive) is not OpportunityArchive):
        raise ValueError("INVALID_COMPILED_ARCHIVE_SCOPE")
    matches = [(row, observation) for row, observation in
               _project(raw, now=now, halted=halted)
               if row.opportunity_key == opportunity_key]
    if len(matches) != 1:
        raise ValueError("COMPILED_OBSERVATION_NOT_IN_MANIFEST")
    row, observation = matches[0]
    digest = archive.match_latest_observation(observation, now=now)
    evidence = replace(row, archive_observation_sha256=digest,
                       holds=tuple(sorted(set(row.holds) | {"PARTY_CLAIMS_NOT_ARCHIVED"})))
    candidates = qualify_suppliers(observation.opportunity, buyer_raw, supplier_raws,
                                   classifications=classifications, region=region,
                                   now=now, halted=halted)
    buyer = normalize_party(buyer_raw)
    roles = {(claim.organization_key, claim.role) for claim in evidence.claims}
    buyer_asserted = (buyer.key, "buyer") in roles
    common = set(evidence.holds) | {"INDEPENDENT_PARTY_VERIFICATION_REQUIRED"}
    if not buyer_asserted:
        common.add("BUYER_ROLE_NOT_ASSERTED_IN_MANIFEST")
    suppliers = []
    for candidate in candidates:
        asserted = (candidate.supplier.key, "supplier") in roles
        holds = common | set(candidate.reasons)
        if not asserted:
            holds.add("SUPPLIER_ROLE_NOT_ASSERTED_IN_MANIFEST")
        suppliers.append(CorrelatedSupplier(candidate.supplier.key, asserted,
                                             tuple(sorted(holds))))
    # In a writable caller's archive, reject a changed latest retrieval
    # before returning. A trusted read-only transaction gives snapshot scope.
    if archive.match_latest_observation(observation, now=now) != digest:
        raise ValueError("COMPILED_ARCHIVE_OBSERVATION_MISSING_OR_CHANGED")
    return OrganizationQualification(evidence, buyer.key, buyer_asserted,
        tuple(sorted(suppliers, key=lambda supplier: supplier.organization_key)))
