"""Historical SEC metadata attached to one exact compiled Atlas candidate.

No identity authentication, qualification upgrade, network, persistence or
commercial permission. Inputs must come from trusted in-process review paths;
this is not an import format or authorization token.
"""
from dataclasses import dataclass, field
from datetime import datetime
import re

from .atlas_sec_provider import SecProviderReview, _REQUIRED_HOLDS
from .atlas_sec_selected import _review_bound_receipt, _validate_claim_scope
from .ocds_parties import OrganizationQualification, OrganizationReview, PartyClaim, CorrelatedSupplier
from .organization_memory import MAX_CLAIMS, _encode_claims
from .sec_company import source_url


@dataclass(frozen=True, slots=True)
class CorrelatedSecMetadata:
    buyer_key: str
    supplier_key: str
    metadata: SecProviderReview
    holds: tuple[str, ...]
    eligible_for_review: bool = field(default=False, init=False)
    independently_verified: bool = field(default=False, init=False)
    external_authority: bool = field(default=False, init=False)
    contact_permission: bool = field(default=False, init=False)


def _digest(value):
    return type(value) is str and re.fullmatch('[0-9a-f]{64}', value) is not None


def _holds(values, limit):
    if (type(values) is not tuple or not 1 <= len(values) <= limit
            or any(type(v) is not str or not re.fullmatch('[A-Z0-9_]{1,96}', v) for v in values)
            or len(set(values)) != len(values)):
        raise ValueError('ATLAS_SEC_CORRELATION_HOLDS_INVALID')
    return set(values)


def correlate_sec_metadata(*, compiled_archive_path, selected_receipt, qualification,
                           supplier_key, report, declared_cik, approved=None,
                           halt_check, clock=None):
    """Join one existing metadata report to a selected historical candidate.

    Exact receipt recall brackets the join. The report and the qualification
    must already have been obtained by the trusted owner; this function does
    not fetch, refresh, authenticate or re-score either. A report from another
    manifest, observation, role or original identifier cannot be reused.
    """
    if approved is not True or halt_check() is not False:
        raise PermissionError('ATLAS_SEC_CORRELATION_DENIED')
    if type(report) is not SecProviderReview:
        raise ValueError('ATLAS_SEC_CORRELATION_REPORT_REQUIRED')

    def perform(receipt, start, _instant, active):
        active()
        if (type(qualification) is not OrganizationQualification
                or type(qualification.evidence) is not OrganizationReview
                or qualification.independently_verified is not False
                or qualification.external_authority is not False):
            raise ValueError('ATLAS_SEC_CORRELATION_SCOPE_INVALID')
        evidence = qualification.evidence
        scope = (receipt.opportunity_key, receipt.manifest_sha256, receipt.observation_sha256)
        if (evidence.opportunity_key, evidence.manifest_sha256, evidence.archive_observation_sha256) != scope:
            raise ValueError('ATLAS_SEC_CORRELATION_SCOPE_INVALID')
        if (evidence.independently_verified is not False or evidence.external_authority is not False
                or type(evidence.claims) is not tuple or not 1 <= len(evidence.claims) <= MAX_CLAIMS
                or any(type(c) is not PartyClaim for c in evidence.claims)
                or _encode_claims(tuple((c.organization_key, c.scheme, c.role) for c in evidence.claims))
                    != _encode_claims(receipt.claims)):
            raise ValueError('ATLAS_SEC_CORRELATION_SCOPE_INVALID')
        rows = qualification.suppliers
        if (not _digest(qualification.buyer_key) or not _digest(supplier_key)
                or type(rows) is not tuple or not 1 <= len(rows) <= 100
                or any(type(row) is not CorrelatedSupplier or not _digest(row.organization_key) for row in rows)
                or len({row.organization_key for row in rows}) != len(rows)):
            raise ValueError('ATLAS_SEC_CORRELATION_CANDIDATE_INVALID')
        selected = [row for row in rows if row.organization_key == supplier_key]
        if len(selected) != 1 or selected[0].eligible_for_review is not False:
            raise ValueError('ATLAS_SEC_CORRELATION_CANDIDATE_INVALID')
        row = selected[0]
        # Both role flags must agree with the freshly recalled claims, not just
        # the party covered by the selected provider response.
        roles = {(c.organization_key, c.role) for c in evidence.claims}
        buyer_asserted = (qualification.buyer_key, 'buyer') in roles
        supplier_asserted = (supplier_key, 'supplier') in roles
        if (qualification.buyer_role_asserted is not buyer_asserted
                or row.supplier_role_asserted is not supplier_asserted):
            raise ValueError('ATLAS_SEC_CORRELATION_CANDIDATE_INVALID')
        role_holds = set()
        if not buyer_asserted:
            role_holds.add('BUYER_ROLE_NOT_ASSERTED_IN_MANIFEST')
        if not supplier_asserted:
            role_holds.add('SUPPLIER_ROLE_NOT_ASSERTED_IN_MANIFEST')
        role = _validate_claim_scope(receipt, report.organization_key, declared_cik)
        expected_key = qualification.buyer_key if role == 'buyer' else supplier_key
        asserted = qualification.buyer_role_asserted if role == 'buyer' else row.supplier_role_asserted
        if (asserted is not True or report.organization_key != expected_key or report.role != role
                or (report.opportunity_key, report.manifest_sha256, report.observation_sha256) != scope
                or report.source_url != source_url(declared_cik) or not _digest(report.response_sha256)
                or type(report.requests) is not int or report.requests != 1
                or any(getattr(report, flag) is not False for flag in (
                    'authenticated_origin', 'independently_verified', 'identity_verified',
                    'external_authority', 'eligible_for_review', 'contact_permission'))
                or type(report.retrieved_at) is not datetime or report.retrieved_at.utcoffset() is None
                or not receipt.captured_at <= report.retrieved_at <= start):
            raise ValueError('ATLAS_SEC_CORRELATION_REPORT_INVALID')
        evidence_holds = _holds(evidence.holds, 128)
        row_holds = _holds(row.holds, 128)
        provider_holds = _holds(report.holds, 34)
        if (not (evidence_holds | role_holds | {'PARTY_CLAIMS_NOT_ARCHIVED', 'INDEPENDENT_PARTY_VERIFICATION_REQUIRED'}) <= row_holds
                or not (_REQUIRED_HOLDS | {'PROVIDER_RESPONSE_NOT_INDEPENDENTLY_AUTHENTICATED',
                                           'ARCHIVED_SCOPE_REVALIDATION_REQUIRED'}) <= provider_holds):
            raise ValueError('ATLAS_SEC_CORRELATION_HOLDS_INVALID')
        result = CorrelatedSecMetadata(qualification.buyer_key, supplier_key, report,
            tuple(sorted(row_holds | provider_holds | {'HISTORICAL_CORPORATE_METADATA_ONLY'})))
        active()
        return result, start

    return _review_bound_receipt(compiled_archive_path=compiled_archive_path,
        selected_receipt=selected_receipt, organization_key=report.organization_key,
        declared_cik=declared_cik, approved=approved, halt_check=halt_check,
        clock=clock, perform=perform)
