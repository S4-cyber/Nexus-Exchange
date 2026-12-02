"""Offline comparison of an explicit Atlas claim with local SEC-format evidence.

The application-local NEXUS-SEC-CIK scheme is not an official org-id code.
No cross-registry inference, source authentication, storage or action authority.
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
import json
import re

from .governor import Action, decide
from .sec_company import normalize_cik, parse_company, source_url

SCHEME = 'NEXUS-SEC-CIK'


@dataclass(frozen=True, slots=True)
class SecClaimReview:
    opportunity_key: str
    manifest_sha256: str
    observation_sha256: str
    organization_key: str
    role: str
    source_url: str
    response_sha256: str
    evaluated_at: datetime
    holds: tuple[str, ...]
    independently_verified: bool = field(default=False, init=False)
    identity_verified: bool = field(default=False, init=False)
    external_authority: bool = field(default=False, init=False)
    eligible_for_review: bool = field(default=False, init=False)


def _digest(value):
    if type(value) is not str or not re.fullmatch('[0-9a-f]{64}', value):
        raise ValueError('INVALID_ORGANIZATION_DIGEST')


def review_sec_claim(*, opportunity_key, manifest_sha256, observation_sha256,
                     claims, organization_key, declared_cik, raw, now,
                     approved=None, halt_check):
    """Compare one trusted caller's reviewed claim with exact local response bytes.

    The caller must separately establish fresh archive scope and file permission.
    Digests identify bytes and scope, not authentic sources or verified identity.
    The source URL is the expected SEC endpoint, not evidence of retrieval.
    """
    def active():
        if approved is not True or not decide(Action.RESEARCH_LOCAL, halted=halt_check()).allowed:
            raise PermissionError('ATLAS_IDENTITY_REVIEW_DENIED')

    active()
    for digest in (opportunity_key, manifest_sha256, observation_sha256, organization_key):
        _digest(digest)
    if type(now) is not datetime or now.utcoffset() is None:
        raise ValueError('ATLAS_IDENTITY_TIME_REQUIRED')
    now = now.astimezone(timezone.utc)
    if type(claims) is not tuple or not 1 <= len(claims) <= 100:
        raise ValueError('INVALID_ORGANIZATION_CLAIMS')
    seen = set()
    selected = None
    for claim in claims:
        if type(claim) is not tuple or len(claim) != 3:
            raise ValueError('INVALID_ORGANIZATION_CLAIM')
        key, scheme, role = claim
        _digest(key)
        if (type(scheme) is not str or not re.fullmatch('[A-Z0-9][A-Z0-9_-]{0,63}', scheme)
                or type(role) is not str or role not in ('buyer', 'supplier') or key in seen):
            raise ValueError('INVALID_ORGANIZATION_CLAIM')
        seen.add(key)
        if key == organization_key:
            selected = (scheme, role)
    if selected is None or selected[0] != SCHEME:
        raise ValueError('ATLAS_SEC_EXACT_SCHEME_REQUIRED')
    cik = normalize_cik(declared_cik)
    # Preserve the original spelling in the claim key; pad only the SEC CIK.
    expected = sha256(json.dumps([SCHEME, declared_cik], ensure_ascii=True,
                                 separators=(',', ':')).encode()).hexdigest()
    if expected != organization_key:
        raise ValueError('ATLAS_SEC_CLAIM_SCOPE_MISMATCH')
    active()
    report = parse_company(raw, cik, now=now, halted=False)
    active()
    holds = tuple(sorted(set(report['reasons']) | {'LOCAL_RESPONSE_ORIGIN_UNAUTHENTICATED',
                                                   'ARCHIVED_SCOPE_REVALIDATION_REQUIRED'}))
    return SecClaimReview(opportunity_key, manifest_sha256, observation_sha256,
                          organization_key, selected[1], source_url(cik),
                          sha256(raw).hexdigest(), now, holds)
