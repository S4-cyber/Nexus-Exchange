from dataclasses import replace
from datetime import datetime, timezone, timedelta
import unittest

from nexus_exchange.atlas_candidate_attachment import bind_candidate_attachment
from nexus_exchange.atlas_sec_correlation import CorrelatedSecMetadata
from nexus_exchange.atlas_sec_provider import SecProviderReview
from nexus_exchange.ocds_parties import OrganizationQualification, OrganizationReview, CorrelatedSupplier

NOW = datetime(2026, 1, 2, tzinfo=timezone.utc)
BUYER, SUPPLIER, OTHER, DIGEST = 'a'*64, 'b'*64, 'd'*64, 'c'*64
EVIDENCE = OrganizationReview('1'*64, '2'*64, '3'*64, 'https://example.org', NOW, NOW,
    (), ('PARTY_CLAIMS_NOT_ARCHIVED',), archive_observation_sha256='4'*64)
ROW = CorrelatedSupplier(SUPPLIER, True, ('PARTY_CLAIMS_NOT_ARCHIVED', 'SUPPLIER_CAPACITY_INSUFFICIENT'))
QUALIFICATION = OrganizationQualification(EVIDENCE, BUYER, True, (ROW,))
REPORT = SecProviderReview('1'*64, '3'*64, '4'*64, SUPPLIER, 'supplier',
    'https://data.sec.gov/submissions/CIK0000000124.json', '5'*64, NOW, ('SOURCE_ASSERTIONS_ONLY',))


class AttachmentHardeningTests(unittest.TestCase):
    def bind(self, qualification=QUALIFICATION, report=REPORT):
        result = CorrelatedSecMetadata(BUYER, SUPPLIER, report,
            tuple(sorted(set(ROW.holds) | set(report.holds) | {'HISTORICAL_CORPORATE_METADATA_ONLY'})))
        return bind_candidate_attachment(qualification=qualification, declaration_sha256=DIGEST,
            supplier_key=SUPPLIER, report=report, correlation=result)

    def test_positive_buyer_and_supplier_metadata(self):
        for report in (REPORT, replace(REPORT, role='buyer', organization_key=BUYER)):
            with self.subTest(role=report.role):
                result = self.bind(report=report)
                self.assertEqual(result.correlation.metadata, report)
                self.assertIs(result.external_authority, False)

    def test_wrong_role_or_unasserted_role(self):
        cases = ((QUALIFICATION, replace(REPORT, role='buyer')),
                 (QUALIFICATION, replace(REPORT, organization_key=OTHER)),
                 (QUALIFICATION, replace(REPORT, role='agent')),
                 (replace(QUALIFICATION, buyer_role_asserted=False), replace(REPORT, role='buyer', organization_key=BUYER)),
                 (replace(QUALIFICATION, suppliers=(replace(ROW, supplier_role_asserted=False),)), REPORT),
                 (replace(QUALIFICATION, buyer_role_asserted=1), REPORT))
        for qualification, report in cases:
            with self.subTest(role=report.role, qualification=qualification), self.assertRaises(ValueError):
                self.bind(qualification, report)

    def test_malformed_or_temporally_impossible_metadata(self):
        for report in (replace(REPORT, response_sha256='invalid'),
                       replace(REPORT, source_url='https://example.org/metadata'),
                       replace(REPORT, source_url='https://data.sec.gov/submissions/CIK0000000000.json'),
                       replace(REPORT, retrieved_at=NOW.replace(tzinfo=None)),
                       replace(REPORT, retrieved_at=NOW-timedelta(seconds=1))):
            with self.subTest(report=report), self.assertRaises(ValueError):
                self.bind(report=report)
        for field in ('opportunity_key', 'manifest_sha256', 'observation_sha256'):
            efield = 'archive_observation_sha256' if field == 'observation_sha256' else field
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.bind(replace(QUALIFICATION, evidence=replace(EVIDENCE, **{efield:'bad'})),
                          replace(REPORT, **{field:'bad'}))

    def test_all_rows_have_unique_valid_keys_and_no_authority(self):
        other = replace(ROW, organization_key=OTHER)
        eligible = replace(other)
        object.__setattr__(eligible, 'eligible_for_review', True)
        for rows in ((ROW, other, other), (ROW, replace(other, organization_key='bad')),
                     (ROW, eligible), (ROW, replace(other, supplier_role_asserted=1))):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.bind(replace(QUALIFICATION, suppliers=rows))

    def test_malformed_holds_cannot_be_normalized_into_valid_union(self):
        for holds in (('SOURCE_ASSERTIONS_ONLY', 'SOURCE_ASSERTIONS_ONLY'),
                      ('bad code',), (), ['SOURCE_ASSERTIONS_ONLY']):
            with self.subTest(holds=holds), self.assertRaises(ValueError):
                self.bind(report=replace(REPORT, holds=holds))
