"""Integration with the actual local archive, selected-file reader and parser."""
from datetime import timedelta
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from nexus_exchange.atlas_sec_selected import review_selected_sec_evidence
from nexus_exchange.atlas_memory_recall import review_claim_receipt
from nexus_exchange.deliverable_files import read_selected_csv
from nexus_exchange.opportunity_archive import OpportunityArchive
from nexus_exchange.organization_memory import retain_compiled_claims, revoke_compiled_claims
from test_ocds_parties import manifest, ArchivedOrganizationProjectionTests, NOW
from test_atlas_sec_evidence import fixture


class SelectedSecIntegrationTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        directory = Path(folder.name).resolve()
        self.archive_path = directory / 'archive.sqlite3'
        self.source_path = directory / 'sec.json'
        self.raw = fixture()
        self.source_path.write_bytes(self.raw)
        data = manifest()
        data['releases'][0]['parties'][0]['identifier'] = dict(scheme='NEXUS-SEC-CIK', id='123')
        observation = ArchivedOrganizationProjectionTests().observation(data)
        with OpportunityArchive(self.archive_path) as archive:
            archive.record([observation])
            receipt = retain_compiled_claims(json.dumps(data).encode(),
                opportunity_key=observation.opportunity.key, archive=archive,
                now=NOW, approved=True, halted=False)
        self.receipt = review_claim_receipt(compiled_archive_path=self.archive_path,
            opportunity_key=receipt.opportunity_key, manifest_sha256=receipt.manifest_sha256,
            approved=True, halt_check=lambda: False, clock=lambda: NOW)
        self.assertEqual(receipt, self.receipt)
        self.key = sha256(b'["NEXUS-SEC-CIK","123"]').hexdigest()

    def review(self, **overrides):
        inputs = dict(compiled_archive_path=self.archive_path, selected_receipt=self.receipt,
            organization_key=self.key, declared_cik='123', approved=True,
            halt_check=lambda: False, clock=lambda: NOW)
        inputs.update(overrides)
        return review_selected_sec_evidence(self.source_path, **inputs)

    def test_real_recall_compare_and_no_storage(self):
        before = self.archive_path.read_bytes()
        result = self.review()
        self.assertEqual(result.organization_key, self.key)
        self.assertEqual(result.observation_sha256, self.receipt.observation_sha256)
        self.assertEqual(result.response_sha256, sha256(self.raw).hexdigest())
        self.assertFalse(result.external_authority)
        self.assertFalse(result.identity_verified)
        self.assertIn('LOCAL_RESPONSE_ORIGIN_UNAUTHENTICATED', result.holds)
        self.assertEqual(self.archive_path.read_bytes(), before)
        self.assertEqual(self.source_path.read_bytes(), self.raw)
        self.assertNotIn(str(self.source_path), repr(result))

    def test_real_expiry_and_revocation_during_file_read(self):
        with self.assertRaises(ValueError):
            self.review(clock=lambda: NOW + timedelta(days=30))

        def read_and_revoke(*args, **kwargs):
            raw = read_selected_csv(*args, **kwargs)
            with OpportunityArchive(self.archive_path) as archive:
                self.assertEqual(revoke_compiled_claims(archive=archive,
                    opportunity_key=self.receipt.opportunity_key,
                    manifest_sha256=self.receipt.manifest_sha256, now=NOW,
                    approved=True, halted=False), 1)
            return raw

        with patch('nexus_exchange.atlas_sec_selected.read_selected_csv', side_effect=read_and_revoke):
            with self.assertRaisesRegex(ValueError, 'RECEIPT_UNAVAILABLE_OR_CHANGED'):
                self.review()
        with self.assertRaisesRegex(ValueError, 'RECEIPT_UNAVAILABLE_OR_CHANGED'):
            self.review()
