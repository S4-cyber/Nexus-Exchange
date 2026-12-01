"""Explicit single public SEC lookup bound to a freshly recalled Atlas receipt."""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import re

from .atlas_sec_evidence import SCHEME
from .atlas_sec_selected import _review_bound_receipt
from .sec_company import fetch_company, normalize_cik, source_url
from .organization_memory import RETENTION


@dataclass(frozen=True, slots=True)
class SecProviderReview:
    """Minimal adapter-reported evidence, not authenticated identity or consent."""
    opportunity_key: str
    manifest_sha256: str
    observation_sha256: str
    organization_key: str
    role: str
    source_url: str
    response_sha256: str
    retrieved_at: datetime
    holds: tuple[str, ...]
    requests: int = field(default=1, init=False)
    authenticated_origin: bool = field(default=False, init=False)
    independently_verified: bool = field(default=False, init=False)
    identity_verified: bool = field(default=False, init=False)
    external_authority: bool = field(default=False, init=False)
    eligible_for_review: bool = field(default=False, init=False)
    contact_permission: bool = field(default=False, init=False)


_DENIAL_FLAGS = ('authenticated_origin', 'independently_verified', 'identity_verified',
                 'solvency_verified', 'capacity_verified', 'contact_permission',
                 'commercial_facts_verified', 'execution_eligible', 'external_authority',
                 'zero_capital_verified', 'filing_history_complete')
_REQUIRED_HOLDS = {'SOURCE_ASSERTIONS_ONLY', 'INDEPENDENT_IDENTITY_REVIEW_REQUIRED',
                   'AUTHORITY_AND_CAPACITY_UNVERIFIED', 'NO_CURRENT_BUYER_DEMAND_EVIDENCE'}


def _project(report, *, receipt, organization_key, declared_cik, start):
    cik = normalize_cik(declared_cik)
    endpoint = source_url(cik)
    if (type(report) is not dict or report.get('format') != 'nexus-atlas-sec-company-v1'
            or report.get('classification') != 'PUBLIC_FILER_METADATA_ONLY'
            or report.get('entity_type') != 'operating' or report.get('cik') != cik
            or report.get('source_url') != endpoint
            or report.get('research_only') is not True
            or any(report.get(flag) is not False for flag in _DENIAL_FLAGS)
            or type(report.get('requests')) is not int or report['requests'] != 1
            or report.get('transport') != 'HTTPS_PUBLIC_METADATA_REQUEST'):
        raise ValueError('ATLAS_SEC_PROVIDER_REPORT_INVALID')
    digest = report.get('raw_sha256')
    reasons = report.get('reasons')
    if (type(digest) is not str or not re.fullmatch('[0-9a-f]{64}', digest)
            or type(reasons) is not list or not 1 <= len(reasons) <= 32
            or any(type(reason) is not str or not re.fullmatch('[A-Z0-9_]{1,96}', reason)
                   for reason in reasons) or not _REQUIRED_HOLDS <= set(reasons)):
        raise ValueError('ATLAS_SEC_PROVIDER_REPORT_INVALID')
    stamp = report.get('retrieved_at')
    if type(stamp) is not str or len(stamp) > 40 or report.get('evaluated_at') != stamp:
        raise ValueError('ATLAS_SEC_PROVIDER_REPORT_INVALID')
    retrieved = datetime.fromisoformat(stamp)
    if retrieved.utcoffset() is None or retrieved.astimezone(timezone.utc).isoformat() != stamp or retrieved < start:
        raise ValueError('ATLAS_SEC_PROVIDER_REPORT_INVALID')
    roles = [role for key, scheme, role in receipt.claims
             if key == organization_key and scheme == SCHEME]
    if len(roles) != 1 or roles[0] not in ('buyer', 'supplier'):
        raise ValueError('ATLAS_SEC_CLAIM_SCOPE_MISMATCH')
    holds = tuple(sorted(set(reasons) | {'PROVIDER_RESPONSE_NOT_INDEPENDENTLY_AUTHENTICATED',
                                        'ARCHIVED_SCOPE_REVALIDATION_REQUIRED'}))
    return SecProviderReview(receipt.opportunity_key, receipt.manifest_sha256,
        receipt.observation_sha256, organization_key, roles[0], endpoint, digest, retrieved, holds)


def review_fetched_sec_evidence(*, compiled_archive_path, selected_receipt,
                                organization_key, declared_cik, requester_organization,
                                requester_email, approved=None, halt_check, clock=None):
    """Authorize one existing SEC adapter read, never outreach or commercial action.

    The trusted owner must explicitly consent to transmitting the selected CIK
    and their actual requester business/contact in the SEC-required header.
    The archive scope is freshly checked before and after the request. No
    retry, raw response, requester data, report persistence or authority grant.
    A request already sent cannot be undone by a later halt or scope change.
    """
    def perform(receipt, start, instant, active):
        # A trusted runtime clock cannot regress between review and transmission.
        previous = start

        def provider_clock():
            nonlocal previous
            current = instant()
            if current < previous:
                raise ValueError('ATLAS_SEC_CLOCK_REGRESSION')
            if not timedelta(0) <= current - receipt.captured_at < RETENTION:
                raise ValueError('ATLAS_SEC_RECEIPT_UNAVAILABLE_OR_CHANGED')
            previous = current
            return current

        active()
        report = fetch_company(declared_cik, requester_organization, requester_email,
            approved=approved, halt_check=halt_check, clock=provider_clock)
        active()
        result = _project(report, receipt=receipt, organization_key=organization_key,
                          declared_cik=declared_cik, start=start)
        return result, result.retrieved_at

    return _review_bound_receipt(compiled_archive_path=compiled_archive_path,
        selected_receipt=selected_receipt, organization_key=organization_key,
        declared_cik=declared_cik, approved=approved, halt_check=halt_check,
        clock=clock, perform=perform)
