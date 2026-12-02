"""Real archive and provider parser; only the external transport is substituted."""
from datetime import timedelta
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from nexus_exchange.atlas_memory_recall import review_claim_receipt
from nexus_exchange.atlas_sec_provider import review_fetched_sec_evidence
from nexus_exchange.opportunity_archive import OpportunityArchive
from nexus_exchange.organization_memory import retain_compiled_claims, revoke_compiled_claims
import test_ocds_parties as ocds
from test_atlas_sec_evidence import fixture


class ProviderArchiveIntegrationTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name).resolve() / 'archive.sqlite3'
        self.data = ocds.manifest()
        self.data['releases'][0]['parties'][0]['identifier'] = dict(scheme='NEXUS-SEC-CIK', id='123')
        observation = ocds.ArchivedOrganizationProjectionTests().observation(self.data)
        with OpportunityArchive(self.path) as archive:
            archive.record([observation])
            receipt = retain_compiled_claims(json.dumps(self.data).encode(),
                opportunity_key=observation.opportunity.key, archive=archive,
                now=ocds.NOW, approved=True, halted=False)
        self.receipt = review_claim_receipt(compiled_archive_path=self.path,
            opportunity_key=receipt.opportunity_key, manifest_sha256=receipt.manifest_sha256,
            approved=True, halt_check=lambda: False, clock=lambda: ocds.NOW)
        self.assertEqual(receipt, self.receipt)
        self.raw = fixture()
        self.key = sha256(b'["NEXUS-SEC-CIK","123"]').hexdigest()
        transport = patch('nexus_exchange.sec_company._request', return_value=(200, self.raw))
        self.request = transport.start()
        self.addCleanup(transport.stop)

    def review(self, **overrides):
        args = dict(compiled_archive_path=self.path, selected_receipt=self.receipt,
                    organization_key=self.key, declared_cik='123', approved=True,
                    requester_organization='Synthetic Review LLC', requester_email='review@example.test',
                    halt_check=lambda: False, clock=lambda: ocds.NOW)
        args.update(overrides)
        return review_fetched_sec_evidence(**args)

    def test_exact_archive_round_trip_is_read_only(self):
        before = self.path.read_bytes()
        result = self.review()
        self.request.assert_called_once()
        self.assertEqual(result.opportunity_key, self.receipt.opportunity_key)
        self.assertEqual(result.manifest_sha256, self.receipt.manifest_sha256)
        self.assertEqual(result.observation_sha256, self.receipt.observation_sha256)
        self.assertEqual(result.organization_key, self.key)
        self.assertEqual(result.response_sha256, sha256(self.raw).hexdigest())
        self.assertEqual(result.role, 'supplier')
        self.assertFalse(result.identity_verified)
        self.assertFalse(result.authenticated_origin)
        self.assertFalse(result.external_authority)
        self.assertIn('PROVIDER_RESPONSE_NOT_INDEPENDENTLY_AUTHENTICATED', result.holds)
        for private in ('SYNTHETIC INDUSTRIES INC', 'PRIVATE_NOT_PROJECTED', 'review@example.test', str(self.path)):
            self.assertNotIn(private, repr(result))
        self.assertEqual(self.path.read_bytes(), before)

    def test_real_revocation_during_request_withholds_and_does_not_retry(self):
        def revoke(*args):
            with OpportunityArchive(self.path) as archive:
                self.assertEqual(revoke_compiled_claims(archive=archive,
                    opportunity_key=self.receipt.opportunity_key,
                    manifest_sha256=self.receipt.manifest_sha256, now=ocds.NOW,
                    approved=True, halted=False), 1)
            return 200, self.raw

        self.request.side_effect = revoke
        with self.assertRaisesRegex(ValueError, 'RECEIPT_UNAVAILABLE_OR_CHANGED'):
            self.review()
        with self.assertRaisesRegex(ValueError, 'RECEIPT_UNAVAILABLE_OR_CHANGED'):
            self.review()
        self.request.assert_called_once()

    def test_real_superseded_and_expired_receipts_prevent_request(self):
        with self.assertRaisesRegex(ValueError, 'RECEIPT_UNAVAILABLE_OR_CHANGED'):
            self.review(clock=lambda: ocds.NOW + timedelta(days=30))
        later = ocds.NOW + timedelta(hours=1)
        self.data['retrieved_at'] = later.isoformat()
        observation = ocds.ArchivedOrganizationProjectionTests().observation(self.data, now=later)
        with OpportunityArchive(self.path) as archive:
            archive.record([observation])
        with self.assertRaisesRegex(ValueError, 'RECEIPT_UNAVAILABLE_OR_CHANGED'):
            self.review(clock=lambda: later)
        self.request.assert_not_called()

    def correlation_inputs(self):
        helper = ocds.ArchivedOrganizationProjectionTests()
        buyer = helper.declaration('b', 'buyer')
        supplier = helper.declaration('123', 'supplier', scheme='NEXUS-SEC-CIK', capacity='1')
        with OpportunityArchive.open_read_only(self.path) as archive:
            qualification = helper.correlate(self.data, archive, self.receipt.opportunity_key,
                                             buyer, [supplier])
        return qualification, self.review()

    def test_real_metadata_candidate_correlation_is_read_only(self):
        from nexus_exchange.atlas_sec_correlation import correlate_sec_metadata
        qualification, report = self.correlation_inputs()
        before = self.path.read_bytes()
        result = correlate_sec_metadata(compiled_archive_path=self.path,
            selected_receipt=self.receipt, qualification=qualification, supplier_key=self.key,
            report=report, declared_cik='123', approved=True, halt_check=lambda: False,
            clock=lambda: ocds.NOW)
        self.assertEqual(result.metadata, report)
        self.assertEqual(result.supplier_key, self.key)
        self.assertIn('SUPPLIER_CAPACITY_INSUFFICIENT', result.holds)
        self.assertIn('INDEPENDENT_IDENTITY_REVIEW_REQUIRED', result.holds)
        self.assertFalse(result.eligible_for_review)
        self.assertFalse(result.external_authority)
        self.assertEqual(self.path.read_bytes(), before)
        self.request.assert_called_once()

    def test_real_revoked_receipt_prevents_candidate_correlation(self):
        from nexus_exchange.atlas_sec_correlation import correlate_sec_metadata
        qualification, report = self.correlation_inputs()
        with OpportunityArchive(self.path) as archive:
            self.assertEqual(revoke_compiled_claims(archive=archive,
                opportunity_key=self.receipt.opportunity_key,
                manifest_sha256=self.receipt.manifest_sha256, now=ocds.NOW,
                approved=True, halted=False), 1)
        with self.assertRaisesRegex(ValueError, 'RECEIPT_UNAVAILABLE_OR_CHANGED'):
            correlate_sec_metadata(compiled_archive_path=self.path,
                selected_receipt=self.receipt, qualification=qualification, supplier_key=self.key,
                report=report, declared_cik='123', approved=True, halt_check=lambda: False,
                clock=lambda: ocds.NOW)
        self.request.assert_called_once()


    def attachment_inputs(self):
        from nexus_exchange.atlas_workspace import CORRELATION_FORMAT, review_selected_correlation
        from nexus_exchange.atlas_sec_candidate import prepare_candidate_preview
        helper = ocds.ArchivedOrganizationProjectionTests()
        compiled = self.path.with_name('compiled.json')
        declarations = self.path.with_name('declarations.json')
        compiled.write_bytes(json.dumps(self.data).encode())
        declaration = dict(format=CORRELATION_FORMAT, opportunity_key=self.receipt.opportunity_key,
            compiled_manifest_sha256=self.receipt.manifest_sha256,
            archive_observation_sha256=self.receipt.observation_sha256,
            buyer=helper.declaration('b', 'buyer'),
            suppliers=[helper.declaration('123', 'supplier', scheme='NEXUS-SEC-CIK', capacity='1')],
            classifications=[dict(scheme='CPV', code='30200000')], region='US')
        declarations.write_bytes(json.dumps(declaration).encode())

        def reader(**kw):
            return review_selected_correlation(compiled, declarations,
                compiled_archive_path=self.path, **kw)

        qualification, digest = reader(clock=lambda: ocds.NOW, halt_check=lambda: False)
        report = self.review()
        preview = prepare_candidate_preview(self.receipt, report, '123', qualification, digest)
        return preview, reader, declarations

    def test_real_two_file_attachment_preserves_exact_scope_and_holds(self):
        from nexus_exchange.atlas_sec_candidate import confirm_candidate_preview
        preview, reader, declarations = self.attachment_inputs()
        before = self.path.read_bytes()
        attachment = confirm_candidate_preview(preview, self.key, read_qualification=reader,
            compiled_archive_path=self.path, approved=True, halt_check=lambda: False,
            clock=lambda: ocds.NOW)
        self.assertEqual(attachment.declaration_sha256, sha256(declarations.read_bytes()).hexdigest())
        self.assertEqual(attachment.release_key, preview.qualification.evidence.release_key)
        self.assertEqual(attachment.scope_kind, 'compiled-opportunity-archive')
        self.assertEqual(attachment.correlation.metadata, preview.report)
        self.assertIn('SUPPLIER_CAPACITY_INSUFFICIENT', attachment.correlation.holds)
        self.assertIn('INDEPENDENT_IDENTITY_REVIEW_REQUIRED', attachment.correlation.holds)
        self.assertFalse(attachment.external_authority)
        self.assertEqual(self.path.read_bytes(), before)
        self.request.assert_called_once()

    def test_real_declaration_byte_drift_rejected_after_preview(self):
        from nexus_exchange.atlas_sec_candidate import confirm_candidate_preview
        preview, reader, declarations = self.attachment_inputs()
        declarations.write_bytes(declarations.read_bytes() + b' ')
        with self.assertRaisesRegex(ValueError, 'ATLAS_CANDIDATE_DECLARATION_CHANGED'):
            confirm_candidate_preview(preview, self.key, read_qualification=reader,
                compiled_archive_path=self.path, approved=True, halt_check=lambda: False,
                clock=lambda: ocds.NOW)
        self.request.assert_called_once()
