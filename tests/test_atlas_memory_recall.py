"""Real local archive and read-only native recall boundary."""
import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexus_exchange.atlas_memory_recall import review_claim_receipt, claim_receipt_text
from nexus_exchange.opportunity_archive import OpportunityArchive
from nexus_exchange.organization_memory import retain_compiled_claims, revoke_compiled_claims

NOW = datetime(2026, 1, 2, tzinfo=timezone.utc)


class AtlasMemoryRecallTests(unittest.TestCase):
    def setup_receipt(self):
        from test_ocds_parties import manifest, ArchivedOrganizationProjectionTests
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name).resolve() / "archive.sqlite3"
        data = manifest()
        observation = ArchivedOrganizationProjectionTests().observation(data)
        with OpportunityArchive(path) as archive:
            archive.record([observation])
            receipt = retain_compiled_claims(json.dumps(data).encode(),
                opportunity_key=observation.opportunity.key, archive=archive,
                now=NOW, approved=True, halted=False)
        return path, data, receipt

    def review(self, path, receipt, **overrides):
        inputs = dict(compiled_archive_path=path, opportunity_key=receipt.opportunity_key,
            manifest_sha256=receipt.manifest_sha256, approved=True,
            halt_check=lambda: False, clock=lambda: NOW)
        inputs.update(overrides)
        return review_claim_receipt(**inputs)

    def test_recall_read_only_after_reopen_and_minimal_projection(self):
        path, _, receipt = self.setup_receipt()
        original = path.read_bytes()
        self.assertEqual(self.review(path, receipt), receipt)
        result = claim_receipt_text(receipt)
        for fragment in (receipt.manifest_sha256, receipt.observation_sha256,
                         receipt.opportunity_key, "NO INDEPENDENT VERIFICATION OR AUTHORITY"):
            self.assertIn(fragment, result)
        for private in ("private@example.org", "Unretained name", str(path)):
            self.assertNotIn(private, result)
        self.assertFalse(receipt.independently_verified)
        self.assertFalse(receipt.external_authority)
        self.assertEqual(path.read_bytes(), original)

    def test_expired_revoked_wrong_scope_and_superseded_receipts_unavailable(self):
        from test_ocds_parties import ArchivedOrganizationProjectionTests
        path, data, receipt = self.setup_receipt()
        self.assertIsNone(self.review(path, receipt, manifest_sha256="0" * 64))
        self.assertIsNone(self.review(path, receipt, clock=lambda: NOW + timedelta(days=30)))
        later = NOW + timedelta(hours=1)
        data["retrieved_at"] = later.isoformat()
        with OpportunityArchive(path) as archive:
            archive.record([ArchivedOrganizationProjectionTests().observation(data, now=later)])
        self.assertIsNone(self.review(path, receipt, clock=lambda: later))
        with OpportunityArchive(path) as archive:
            self.assertEqual(revoke_compiled_claims(archive=archive,
                opportunity_key=receipt.opportunity_key, manifest_sha256=receipt.manifest_sha256,
                now=later, approved=True, halted=False), 1)
        self.assertIsNone(self.review(path, receipt, clock=lambda: later))
        self.assertIn("unavailable", claim_receipt_text(None).lower())

    def test_denied_or_unknown_state_never_opens_and_no_missing_archive_creation(self):
        path, _, receipt = self.setup_receipt()
        with patch.object(OpportunityArchive, "open_read_only") as reader:
            for approved, halted in ((False, False), (1, False), (True, None), (True, True)):
                with self.assertRaises(PermissionError):
                    self.review(path, receipt, approved=approved, halt_check=lambda: halted)
            with self.assertRaises(ValueError):
                self.review(path, receipt, manifest_sha256="bad")
            state = iter((False, True))
            with self.assertRaises(PermissionError):
                self.review(path, receipt, halt_check=lambda: next(state))
            reader.assert_not_called()
        missing = path.with_name("missing.sqlite3")
        with self.assertRaises(ValueError):
            self.review(missing, receipt)
        self.assertFalse(missing.exists())

    def test_halt_after_recall_withholds_and_corruption_rejected(self):
        path, _, receipt = self.setup_receipt()
        state = iter((False, False, False, True))
        with self.assertRaises(PermissionError):
            self.review(path, receipt, halt_check=lambda: next(state))
        with OpportunityArchive(path) as archive:
            archive.db.execute("UPDATE main.organization_claims_v1 SET claims_json='bad'")
        with self.assertRaises(ValueError):
            self.review(path, receipt)
