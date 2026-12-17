"""Explicit source selection, preview pins and existing-archive-only retention."""
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from nexus_exchange.atlas_memory_retain import preview_selected_receipts, retain_selected_receipt
from nexus_exchange.opportunity_archive import OpportunityArchive

NOW = datetime(2026, 1, 2, tzinfo=timezone.utc)
KEY = 'a' * 64
OBS = 'b' * 64
RAW = b'synthetic selected source'
MANIFEST = sha256(RAW).hexdigest()


class AtlasRetentionBoundaryTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.source = Path(temp.name) / 'source.json'
        self.source.write_bytes(RAW)
        self.archive = Path(temp.name) / 'archive.db'
        with OpportunityArchive(self.archive):
            pass
        self.row = SimpleNamespace(opportunity_key=KEY, manifest_sha256=MANIFEST,
            archive_observation_sha256=OBS,
            claims=(SimpleNamespace(organization_key='c' * 64, scheme='EXAMPLE', role='buyer'),))
        self.reader = self.mock('nexus_exchange.atlas_memory_retain.read_selected_csv',
                                side_effect=lambda path, **kw: Path(path).read_bytes())
        self.batch = self.mock('nexus_exchange.atlas_memory_retain.inspect_archived_organization_batch',
                               return_value=(self.row,))
        self.single = self.mock('nexus_exchange.ocds_parties.inspect_archived_organizations',
                                return_value=self.row)

    def mock(self, target, **kwargs):
        p = patch(target, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def preview(self, **overrides):
        args = dict(compiled_archive_path=self.archive, halt_check=lambda: False, clock=lambda: NOW)
        args.update(overrides)
        return preview_selected_receipts(self.source, **args)

    def retain(self, preview, **overrides):
        args = dict(compiled_archive_path=self.archive, preview=preview, approved=True,
                    halt_check=lambda: False, clock=lambda: NOW)
        args.update(overrides)
        return retain_selected_receipt(self.source, **args)

    def tables(self):
        db = sqlite3.connect(self.archive)
        try:
            return tuple(r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"))
        finally:
            db.close()

    def test_preview_read_only_and_exact_retention_without_archive_migration(self):
        before = self.tables()
        preview, = self.preview()
        self.assertEqual(self.tables(), before)
        self.assertEqual(preview.opportunity_key, KEY)
        self.assertEqual(preview.manifest_sha256, MANIFEST)
        self.assertEqual(preview.observation_sha256, OBS)
        self.assertEqual(preview.claims, (('c' * 64, 'EXAMPLE', 'buyer'),))
        self.assertFalse(preview.external_authority)
        receipt = self.retain(preview)
        self.assertEqual(receipt.claims, preview.claims)
        self.assertEqual(receipt, self.retain(preview))
        self.assertEqual(set(self.tables()) - set(before), {'organization_claims_v1'})

    def test_missing_archive_never_created(self):
        preview, = self.preview()
        missing = self.archive.with_name('missing.db')
        with self.assertRaises((ValueError, OSError)):
            self.retain(preview, compiled_archive_path=missing)
        self.assertFalse(missing.exists())

    def test_nonarchive_file_never_migrated(self):
        preview, = self.preview()
        other = self.archive.with_name('other.db')
        db = sqlite3.connect(other)
        db.execute('CREATE TABLE unrelated (v TEXT)')
        db.close()
        original = other.read_bytes()
        with self.assertRaises(ValueError):
            self.retain(preview, compiled_archive_path=other)
        self.assertEqual(other.read_bytes(), original)

    def test_changed_selected_bytes_rejected_before_projection(self):
        preview, = self.preview()
        self.source.write_bytes(RAW + b' ')
        with self.assertRaises(ValueError):
            self.retain(preview)
        self.single.assert_not_called()
        self.assertNotIn('organization_claims_v1', self.tables())

    def test_denied_or_unknown_before_source_read(self):
        preview, = self.preview()
        self.reader.reset_mock()
        for approved, halted in ((False, False), (1, False), (True, True), (True, None), (True, 0)):
            with self.subTest(approved=approved, halted=halted), self.assertRaises(PermissionError):
                self.retain(preview, approved=approved, halt_check=lambda: halted)
        self.reader.assert_not_called()
        self.single.assert_not_called()

    def test_halt_after_source_read_rejects_before_projection(self):
        preview, = self.preview()
        self.reader.reset_mock()
        with self.assertRaises(PermissionError):
            self.retain(preview, halt_check=lambda: self.reader.called)
        self.single.assert_not_called()
        self.assertNotIn('organization_claims_v1', self.tables())

    def test_halt_after_fresh_projection_rolls_back(self):
        preview, = self.preview()
        with self.assertRaises(PermissionError):
            self.retain(preview, halt_check=lambda: self.single.called)
        self.assertNotIn('organization_claims_v1', self.tables())

    def test_unknown_preview_rejected_before_source_read(self):
        with self.assertRaises(ValueError):
            self.retain(object())
        self.reader.assert_not_called()


class AtlasRetentionRealSourceTests(unittest.TestCase):
    def test_selected_file_round_trip_and_changed_archive(self):
        import json
        from datetime import timedelta
        from test_ocds_parties import manifest, ArchivedOrganizationProjectionTests
        from nexus_exchange.atlas_memory_recall import review_claim_receipt
        data = manifest()
        observation = ArchivedOrganizationProjectionTests().observation(data)
        with TemporaryDirectory() as root:
            path = Path(root) / 'source.json'
            archive_path = Path(root) / 'archive.db'
            path.write_bytes(json.dumps(data).encode())
            with OpportunityArchive(archive_path) as archive:
                archive.record([observation])
            args = dict(compiled_archive_path=archive_path, halt_check=lambda: False, clock=lambda: NOW)
            preview, = preview_selected_receipts(path, **args)
            receipt = retain_selected_receipt(path, preview=preview, approved=True, **args)
            self.assertEqual(receipt, review_claim_receipt(opportunity_key=preview.opportunity_key,
                manifest_sha256=preview.manifest_sha256, approved=True, **args))
            self.assertFalse(receipt.independently_verified)
            later = NOW + timedelta(hours=1)
            data['retrieved_at'] = later.isoformat()
            with OpportunityArchive(archive_path) as archive:
                archive.record([ArchivedOrganizationProjectionTests().observation(data, now=later)])
            args['clock'] = lambda: later
            with self.assertRaises(ValueError):
                retain_selected_receipt(path, preview=preview, approved=True, **args)
            self.assertIsNone(review_claim_receipt(opportunity_key=preview.opportunity_key,
                manifest_sha256=preview.manifest_sha256, approved=True, **args))
