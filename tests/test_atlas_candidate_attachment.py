from dataclasses import replace, FrozenInstanceError
from datetime import datetime, timezone
import unittest

from nexus_exchange.atlas_candidate_attachment import bind_candidate_attachment
from nexus_exchange.atlas_sec_correlation import CorrelatedSecMetadata
from nexus_exchange.atlas_sec_provider import SecProviderReview
from nexus_exchange.ocds_parties import OrganizationQualification, OrganizationReview, CorrelatedSupplier

NOW = datetime(2026, 1, 2, tzinfo=timezone.utc)
BUYER, SUPPLIER, DIGEST = 'a'*64, 'b'*64, 'c'*64
EVIDENCE = OrganizationReview('1'*64, '2'*64, '3'*64, 'https://example.org', NOW, NOW,
    (), ('PARTY_CLAIMS_NOT_ARCHIVED',), archive_observation_sha256='4'*64)
ROW = CorrelatedSupplier(SUPPLIER, True, ('PARTY_CLAIMS_NOT_ARCHIVED', 'SUPPLIER_CAPACITY_INSUFFICIENT'))
QUALIFICATION = OrganizationQualification(EVIDENCE, BUYER, True, (ROW,))
REPORT = SecProviderReview('1'*64, '3'*64, '4'*64, SUPPLIER, 'supplier',
    'https://data.sec.gov/submissions/CIK0000000124.json', '5'*64, NOW, ('SOURCE_ASSERTIONS_ONLY',))
RESULT = CorrelatedSecMetadata(BUYER, SUPPLIER, REPORT,
    tuple(sorted(ROW.holds + REPORT.holds + ('HISTORICAL_CORPORATE_METADATA_ONLY',))))


class AttachmentTests(unittest.TestCase):
    def bind(self, **changes):
        args = dict(qualification=QUALIFICATION, declaration_sha256=DIGEST, supplier_key=SUPPLIER,
                    report=REPORT, correlation=RESULT)
        return bind_candidate_attachment(**dict(args, **changes))

    def test_exact_binding_is_immutable_and_archive_scoped(self):
        result = self.bind()
        self.assertEqual(result.declaration_sha256, DIGEST)
        self.assertEqual(result.release_key, EVIDENCE.release_key)
        self.assertEqual(result.correlation, RESULT)
        self.assertEqual(result.scope_kind, 'compiled-opportunity-archive')
        self.assertIs(result.historical_only, True)
        self.assertIs(result.external_authority, False)
        with self.assertRaises(FrozenInstanceError):
            result.declaration_sha256 = '0'*64

    def test_rejects_changed_result_or_source_scope(self):
        for changes in (dict(correlation=replace(RESULT, buyer_key='0'*64)),
                        dict(correlation=replace(RESULT, supplier_key='0'*64)),
                        dict(correlation=replace(RESULT, metadata=replace(REPORT, response_sha256='0'*64))),
                        dict(qualification=replace(QUALIFICATION, evidence=replace(EVIDENCE,
                             archive_observation_sha256='0'*64))), dict(declaration_sha256='bad'),
                        dict(qualification=replace(QUALIFICATION, suppliers=(ROW, ROW)))):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.bind(**changes)

    def test_no_dropped_or_added_holds(self):
        for holds in (RESULT.holds[1:], RESULT.holds + ('EXTRA_HOLD',), tuple(reversed(RESULT.holds))):
            with self.subTest(holds=holds), self.assertRaises(ValueError):
                self.bind(correlation=replace(RESULT, holds=holds))

    def test_no_authority_or_bool_int_alias(self):
        for flag, value in (('external_authority', True), ('contact_permission', 0),
                            ('eligible_for_review', True), ('independently_verified', 0)):
            altered = replace(RESULT)
            object.__setattr__(altered, flag, value)
            with self.subTest(flag=flag), self.assertRaises(ValueError):
                self.bind(correlation=altered)
        altered = replace(REPORT)
        object.__setattr__(altered, 'requests', True)
        with self.assertRaises(ValueError):
            self.bind(correlation=replace(RESULT, metadata=altered))
