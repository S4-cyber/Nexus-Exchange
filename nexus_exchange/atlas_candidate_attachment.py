"""Bind an already reviewed Atlas result to its exact declaration and archive scope.

Historical research only. Compiled archive observation digests are not Scout
lead-store observation digests; this is not a Council plan or authority token.
"""
from dataclasses import dataclass, field
from datetime import datetime
import re

from .atlas_sec_correlation import CorrelatedSecMetadata
from .atlas_sec_provider import SecProviderReview
from .ocds_parties import OrganizationQualification, OrganizationReview, CorrelatedSupplier


@dataclass(frozen=True, slots=True)
class CandidateAttachment:
    declaration_sha256: str
    release_key: str
    correlation: CorrelatedSecMetadata
    scope_kind: str = field(default='compiled-opportunity-archive', init=False)
    historical_only: bool = field(default=True, init=False)
    external_authority: bool = field(default=False, init=False)


def _digest(value):
    return type(value) is str and re.fullmatch('[0-9a-f]{64}', value) is not None


def _valid_holds(values, limit):
    return (type(values) is tuple and 1 <= len(values) <= limit
            and all(type(value) is str and re.fullmatch('[A-Z0-9_]{1,96}', value)
                    for value in values) and len(set(values)) == len(values))


def _aware(value):
    return type(value) is datetime and value.utcoffset() is not None


def bind_candidate_attachment(*, qualification, declaration_sha256, supplier_key,
                              report, correlation):
    """Check the trusted correlation result before handing it to another consumer.

    Call only after fresh receipt-bound correlation. No archive lookup, permission,
    identity verification, score update or cross-store scope equivalence follows.
    """
    if (type(qualification) is not OrganizationQualification
            or type(qualification.evidence) is not OrganizationReview
            or type(report) is not SecProviderReview
            or type(correlation) is not CorrelatedSecMetadata
            or type(correlation.metadata) is not SecProviderReview
            or not all(_digest(value) for value in (declaration_sha256, supplier_key,
                qualification.buyer_key, qualification.evidence.release_key,
                report.opportunity_key, report.manifest_sha256, report.observation_sha256,
                report.organization_key, report.response_sha256))):
        raise ValueError('ATLAS_ATTACHMENT_INVALID')
    evidence = qualification.evidence
    if (qualification.independently_verified is not False
            or qualification.external_authority is not False
            or evidence.independently_verified is not False
            or evidence.external_authority is not False
            or type(qualification.buyer_role_asserted) is not bool
            or not _aware(evidence.retrieved_at) or not _aware(report.retrieved_at)
            or report.retrieved_at < evidence.retrieved_at
            or type(report.source_url) is not str
            or re.fullmatch(r'https://data[.]sec[.]gov/submissions/CIK[0-9]{10}[.]json',
                            report.source_url) is None
            or report.source_url.endswith('CIK0000000000.json')
            or correlation.metadata != report
            or correlation.buyer_key != qualification.buyer_key
            or correlation.supplier_key != supplier_key
            or (report.opportunity_key, report.manifest_sha256, report.observation_sha256)
                != (evidence.opportunity_key, evidence.manifest_sha256, evidence.archive_observation_sha256)
            or any(getattr(correlation, flag) is not False for flag in (
                'eligible_for_review', 'independently_verified', 'external_authority', 'contact_permission'))
            or any(getattr(meta, flag) is not False for meta in (report, correlation.metadata)
                   for flag in ('authenticated_origin', 'independently_verified', 'identity_verified',
                                'external_authority', 'eligible_for_review', 'contact_permission'))
            or any(type(meta.requests) is not int or meta.requests != 1
                   for meta in (report, correlation.metadata))):
        raise ValueError('ATLAS_ATTACHMENT_SCOPE_CHANGED')
    rows = qualification.suppliers
    if (type(rows) is not tuple or not 1 <= len(rows) <= 100
            or any(type(row) is not CorrelatedSupplier or not _digest(row.organization_key)
                   or type(row.supplier_role_asserted) is not bool
                   or row.eligible_for_review is not False for row in rows)
            or len({row.organization_key for row in rows}) != len(rows)):
        raise ValueError('ATLAS_ATTACHMENT_INVALID')
    selected = tuple(row for row in rows if row.organization_key == supplier_key)
    if len(selected) != 1 or selected[0].eligible_for_review is not False:
        raise ValueError('ATLAS_ATTACHMENT_SCOPE_CHANGED')
    if not ((report.role == 'buyer' and report.organization_key == qualification.buyer_key
             and qualification.buyer_role_asserted is True)
            or (report.role == 'supplier' and report.organization_key == supplier_key
                and selected[0].supplier_role_asserted is True)):
        raise ValueError('ATLAS_ATTACHMENT_SCOPE_CHANGED')
    if not (_valid_holds(report.holds, 34) and _valid_holds(selected[0].holds, 128)):
        raise ValueError('ATLAS_ATTACHMENT_HOLDS_CHANGED')
    expected_holds = tuple(sorted(set(selected[0].holds) | set(report.holds)
                                  | {'HISTORICAL_CORPORATE_METADATA_ONLY'}))
    if correlation.holds != expected_holds:
        raise ValueError('ATLAS_ATTACHMENT_HOLDS_CHANGED')
    return CandidateAttachment(declaration_sha256, evidence.release_key, correlation)
