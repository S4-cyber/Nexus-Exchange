from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import unittest
from unittest.mock import patch, sentinel

from nexus_exchange.atlas_sec_correlation import correlate_sec_metadata
from nexus_exchange.atlas_sec_provider import SecProviderReview
from nexus_exchange.ocds_parties import PartyClaim, OrganizationReview, OrganizationQualification, CorrelatedSupplier
from nexus_exchange.organization_memory import ClaimReceipt

NOW = datetime(2026, 1, 2, tzinfo=timezone.utc)
SCHEME = 'NEXUS-SEC-CIK'
BUYER = sha256(b'["NEXUS-SEC-CIK","123"]').hexdigest()
SUPPLIER = sha256(b'["NEXUS-SEC-CIK","124"]').hexdigest()
OTHER = 'd' * 64
CLAIMS = ((BUYER, SCHEME, 'buyer'), (SUPPLIER, SCHEME, 'supplier'))
RECEIPT = ClaimReceipt('a' * 64, 'b' * 64, 'c' * 64, NOW, CLAIMS)
EVIDENCE = OrganizationReview(RECEIPT.opportunity_key, 'e' * 64, RECEIPT.manifest_sha256,
    'https://example.org/compiled', NOW, NOW, tuple(PartyClaim(*c) for c in CLAIMS),
    ('PARTY_CLAIMS_NOT_ARCHIVED', 'SOURCE_ASSERTED_ORGANIZATIONS_ONLY'),
    archive_observation_sha256=RECEIPT.observation_sha256)
ROW_HOLDS = tuple(sorted(EVIDENCE.holds + ('INDEPENDENT_PARTY_VERIFICATION_REQUIRED',
                                          'SUPPLIER_CAPACITY_INSUFFICIENT')))
ROW = CorrelatedSupplier(SUPPLIER, True, ROW_HOLDS)
QUALIFICATION = OrganizationQualification(EVIDENCE, BUYER, True, (ROW,
    CorrelatedSupplier(OTHER, False, ROW_HOLDS + ('SUPPLIER_ROLE_NOT_ASSERTED_IN_MANIFEST',))))
PROVIDER_HOLDS = tuple(sorted(('SOURCE_ASSERTIONS_ONLY', 'INDEPENDENT_IDENTITY_REVIEW_REQUIRED',
    'AUTHORITY_AND_CAPACITY_UNVERIFIED', 'NO_CURRENT_BUYER_DEMAND_EVIDENCE',
    'PROVIDER_RESPONSE_NOT_INDEPENDENTLY_AUTHENTICATED', 'ARCHIVED_SCOPE_REVALIDATION_REQUIRED')))
REPORT = SecProviderReview(RECEIPT.opportunity_key, RECEIPT.manifest_sha256,
    RECEIPT.observation_sha256, SUPPLIER, 'supplier',
    'https://data.sec.gov/submissions/CIK0000000124.json', 'f' * 64, NOW, PROVIDER_HOLDS)


class SecCorrelationTests(unittest.TestCase):
    def setUp(self):
        recall = patch('nexus_exchange.atlas_sec_selected.review_claim_receipt', return_value=RECEIPT)
        self.recall = recall.start()
        self.addCleanup(recall.stop)

    def review(self, **changes):
        args = dict(compiled_archive_path=sentinel.archive, selected_receipt=RECEIPT,
                    qualification=QUALIFICATION, supplier_key=SUPPLIER, report=REPORT,
                    declared_cik='124', approved=True, halt_check=lambda: False, clock=lambda: NOW)
        args.update(changes)
        return correlate_sec_metadata(**args)

    def test_exact_supplier_preserves_all_holds_without_promoting(self):
        result = self.review()
        self.assertEqual(result.supplier_key, SUPPLIER)
        self.assertEqual(result.buyer_key, BUYER)
        self.assertEqual(result.metadata, REPORT)
        self.assertTrue(set(ROW_HOLDS + PROVIDER_HOLDS) <= set(result.holds))
        self.assertFalse(result.eligible_for_review)
        self.assertFalse(result.independently_verified)
        self.assertFalse(result.external_authority)
        self.assertFalse(result.contact_permission)
        self.assertEqual(self.recall.call_count, 2)
        self.assertNotIn(OTHER, repr(result))

    def test_buyer_metadata_can_be_linked_only_to_selected_candidate(self):
        report = replace(REPORT, organization_key=BUYER, role='buyer',
                         source_url='https://data.sec.gov/submissions/CIK0000000123.json')
        result = self.review(report=report, declared_cik='123')
        self.assertEqual(result.metadata.role, 'buyer')
        self.assertEqual(result.supplier_key, SUPPLIER)
        self.assertFalse(result.eligible_for_review)

    def test_scope_and_exact_spelling_mismatch(self):
        for changes in (dict(supplier_key=OTHER), dict(declared_cik='0000000124'),
                        dict(report=replace(REPORT, observation_sha256='0'*64)),
                        dict(report=replace(REPORT, role='buyer')),
                        dict(report=replace(REPORT, source_url='https://example.org')),
                        dict(qualification=replace(QUALIFICATION, evidence=replace(EVIDENCE, manifest_sha256='0'*64))),
                        dict(qualification=replace(QUALIFICATION, evidence=replace(EVIDENCE, claims=EVIDENCE.claims[:1]))),
                        dict(qualification=replace(QUALIFICATION, suppliers=(ROW, ROW)))):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.review(**changes)

    def test_missing_holds_invalid_response_or_time_fail_closed(self):
        for report in (replace(REPORT, holds=()), replace(REPORT, response_sha256='not-a-digest'),
                       replace(REPORT, retrieved_at=NOW + timedelta(seconds=1)),
                       replace(REPORT, retrieved_at=NOW - timedelta(seconds=1)),
                       replace(REPORT, retrieved_at=NOW.replace(tzinfo=None))):
            with self.subTest(report=report), self.assertRaises(ValueError):
                self.review(report=report)
        with self.assertRaises(ValueError):
            self.review(qualification=replace(QUALIFICATION, suppliers=(replace(ROW, holds=()),)))

    def test_recall_revocation_or_expiry_withholds_projection(self):
        for current in (None, replace(RECEIPT, observation_sha256='0'*64)):
            self.recall.side_effect = (RECEIPT, current)
            with self.subTest(current=current), self.assertRaises(ValueError):
                self.review()
        self.recall.side_effect = None
        with self.assertRaises(ValueError):
            self.review(clock=lambda: NOW + timedelta(days=30))

    def test_denial_precedes_recall(self):
        for changes in (dict(approved=None), dict(approved=1), dict(halt_check=lambda: True),
                        dict(halt_check=lambda: None), dict(halt_check=lambda: 0)):
            with self.subTest(changes=changes), self.assertRaises(PermissionError):
                self.review(**changes)
        self.recall.assert_not_called()

    def test_supplier_report_rejects_inconsistent_buyer_role(self):
        for qualification in (replace(QUALIFICATION, buyer_key=OTHER),
                              replace(QUALIFICATION, buyer_role_asserted=False),
                              replace(QUALIFICATION, buyer_role_asserted=1)):
            with self.subTest(qualification=qualification), self.assertRaises(ValueError):
                self.review(qualification=qualification)

    def test_buyer_report_rejects_inconsistent_supplier_role(self):
        report = replace(REPORT, organization_key=BUYER, role='buyer',
                         source_url='https://data.sec.gov/submissions/CIK0000000123.json')
        for row in (replace(ROW, supplier_role_asserted=False),
                    replace(ROW, supplier_role_asserted=1),
                    replace(ROW, organization_key=OTHER)):
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.review(report=report, declared_cik='123', supplier_key=row.organization_key,
                            qualification=replace(QUALIFICATION, suppliers=(row,)))

    def test_absent_role_requires_hold_and_preserves_it(self):
        qualification = replace(QUALIFICATION, buyer_key=OTHER, buyer_role_asserted=False)
        with self.assertRaises(ValueError):
            self.review(qualification=qualification)
        row = replace(ROW, holds=ROW_HOLDS + ('BUYER_ROLE_NOT_ASSERTED_IN_MANIFEST',))
        result = self.review(qualification=replace(qualification, suppliers=(row,)))
        self.assertIn('BUYER_ROLE_NOT_ASSERTED_IN_MANIFEST', result.holds)
        self.assertFalse(result.external_authority)
        self.assertFalse(result.eligible_for_review)

    def test_buyer_report_preserves_unasserted_supplier_hold(self):
        report = replace(REPORT, organization_key=BUYER, role='buyer',
                         source_url='https://data.sec.gov/submissions/CIK0000000123.json')
        row = CorrelatedSupplier(OTHER, False, ROW_HOLDS)
        with self.assertRaises(ValueError):
            self.review(report=report, declared_cik='123', supplier_key=OTHER,
                        qualification=replace(QUALIFICATION, suppliers=(row,)))
        result = self.review(report=report, declared_cik='123', supplier_key=OTHER)
        self.assertIn('SUPPLIER_ROLE_NOT_ASSERTED_IN_MANIFEST', result.holds)
        self.assertFalse(result.contact_permission)
