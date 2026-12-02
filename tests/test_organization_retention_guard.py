"""Receipt retention transaction tests with a substituted source projection."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import sqlite3
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from nexus_exchange.opportunity_archive import OpportunityArchive
from nexus_exchange.organization_memory import retain_compiled_claims

NOW = datetime(2026, 1, 2, tzinfo=timezone.utc)
KEY = 'a' * 64
OBS = 'b' * 64
RAW = b'synthetic projection fixture'
MANIFEST = sha256(RAW).hexdigest()


class OrganizationRetentionGuardTests(unittest.TestCase):
    def setUp(self):
        self.archive = OpportunityArchive(':memory:')
        self.addCleanup(self.archive.db.close)
        self.db = self.archive.db
        self.projection = SimpleNamespace(manifest_sha256=MANIFEST, archive_observation_sha256=OBS,
            claims=(SimpleNamespace(organization_key='c' * 64, scheme='EXAMPLE', role='buyer'),))
        mock = patch('nexus_exchange.ocds_parties.inspect_archived_organizations', return_value=self.projection)
        self.inspect = mock.start()
        self.addCleanup(mock.stop)

    def retain(self, **overrides):
        args = dict(opportunity_key=KEY, archive=self.archive, now=NOW, approved=True, halted=False,
                    expected_manifest_sha256=MANIFEST, expected_observation_sha256=OBS, halt_check=lambda: False)
        args.update(overrides)
        return retain_compiled_claims(RAW, **args)

    def has_table(self):
        return self.db.execute("SELECT 1 FROM main.sqlite_master WHERE name='organization_claims_v1'").fetchone() is not None

    def test_pin_match_replay_preserves_capture_and_scope(self):
        first = self.retain()
        self.assertEqual(first, self.retain(now=NOW + timedelta(hours=1)))
        self.assertEqual(first.manifest_sha256, MANIFEST)
        self.assertEqual(first.observation_sha256, OBS)
        self.assertFalse(first.external_authority)
        self.assertEqual(self.db.execute('SELECT count(*) FROM main.organization_claims_v1').fetchone(), (1,))

    def test_bad_or_incomplete_preview_pins_never_create_table(self):
        for pins in (dict(expected_manifest_sha256=None), dict(expected_observation_sha256='bad'),
                     dict(expected_manifest_sha256='0' * 64), dict(expected_observation_sha256='0' * 64)):
            with self.subTest(pins=pins), self.assertRaises(ValueError):
                self.retain(**pins)
            self.assertFalse(self.has_table())
            self.assertFalse(self.db.in_transaction)

    def test_denial_after_projection_or_after_insert_rolls_back_schema_and_rows(self):
        def check_after_projection():
            return self.inspect.called
        with self.assertRaises(PermissionError):
            self.retain(halt_check=check_after_projection)
        self.assertFalse(self.has_table())
        def check_after_insert():
            return self.has_table() and self.db.execute('SELECT count(*) FROM main.organization_claims_v1').fetchone() == (1,)
        with self.assertRaises(PermissionError):
            self.retain(halt_check=check_after_insert)
        self.assertFalse(self.has_table())
        self.assertFalse(self.db.in_transaction)

    def test_denial_or_unknown_before_projection(self):
        for approved, halted, dynamic in ((False, False, False), (1, False, False), (True, True, False),
                                          (True, None, False), (True, False, None), (True, False, 0)):
            with self.subTest(approved=approved, halted=halted, dynamic=dynamic), self.assertRaises(PermissionError):
                self.retain(approved=approved, halted=halted, halt_check=lambda: dynamic)
        self.inspect.assert_not_called()
        self.assertFalse(self.has_table())

    def test_halt_after_write_lock_never_projects_source(self):
        with self.assertRaises(PermissionError):
            self.retain(halt_check=lambda: self.db.in_transaction)
        self.inspect.assert_not_called()
        self.assertFalse(self.db.in_transaction)
        self.assertFalse(self.has_table())

    def test_legacy_unpinned_call_remains_compatible(self):
        first = self.retain(expected_manifest_sha256=None, expected_observation_sha256=None,
                            halt_check=None)
        self.assertEqual(self.retain(), first)

    def test_main_and_temp_triggers_rejected_without_mutating_existing_receipt(self):
        self.retain()
        self.db.execute('CREATE TRIGGER block BEFORE INSERT ON organization_claims_v1 BEGIN SELECT RAISE(IGNORE); END')
        with self.assertRaises(ValueError):
            self.retain()
        self.db.execute('DROP TRIGGER main.block')
        self.db.execute('CREATE TEMP TRIGGER block BEFORE INSERT ON main.organization_claims_v1 BEGIN SELECT RAISE(IGNORE); END')
        with self.assertRaises(ValueError):
            self.retain()
        self.assertEqual(self.db.execute('SELECT count(*) FROM main.organization_claims_v1').fetchone(), (1,))
        self.assertFalse(self.db.in_transaction)

    def test_duplicate_corrupt_scope_rejected_without_mutation(self):
        self.retain()
        self.db.execute('ALTER TABLE main.organization_claims_v1 RENAME TO original_claims')
        self.db.execute('CREATE TABLE main.organization_claims_v1 AS SELECT * FROM main.original_claims')
        self.db.execute('INSERT INTO main.organization_claims_v1 SELECT * FROM main.original_claims')
        with self.assertRaises(ValueError):
            self.retain()
        self.assertEqual(self.db.execute('SELECT count(*) FROM main.organization_claims_v1').fetchone(), (2,))
        self.assertFalse(self.db.in_transaction)

    def test_caller_transaction_remains_owned_by_caller(self):
        self.db.execute('BEGIN')
        self.db.execute('CREATE TABLE caller_pending (v TEXT)')
        with self.assertRaises(sqlite3.OperationalError):
            self.retain()
        self.assertTrue(self.db.in_transaction)
        self.db.execute('ROLLBACK')
        self.assertFalse(self.has_table())
        self.assertIsNone(self.db.execute("SELECT 1 FROM main.sqlite_master WHERE name='caller_pending'").fetchone())


class OrganizationRetentionIntegrationTests(unittest.TestCase):
    """Use real compiled source and archive projections in repository CI."""

    def setup_review(self):
        import json
        from test_ocds_parties import manifest, ArchivedOrganizationProjectionTests
        from nexus_exchange.ocds_parties import inspect_archived_organizations
        data = manifest()
        observation = ArchivedOrganizationProjectionTests().observation(data)
        archive = OpportunityArchive(':memory:')
        self.addCleanup(archive.db.close)
        archive.record([observation])
        raw = json.dumps(data).encode()
        preview = inspect_archived_organizations(raw, opportunity_key=observation.opportunity.key,
            archive=archive, now=NOW, halted=False)
        args = dict(opportunity_key=preview.opportunity_key, archive=archive, now=NOW,
                    approved=True, halted=False, halt_check=lambda: False,
                    expected_manifest_sha256=preview.manifest_sha256,
                    expected_observation_sha256=preview.archive_observation_sha256)
        return archive, data, raw, preview, args

    def test_changed_bytes_rejected_even_when_normalized_observation_matches(self):
        import json
        archive, data, raw, preview, args = self.setup_review()
        changed = json.dumps(data, indent=2).encode()
        self.assertNotEqual(changed, raw)
        with self.assertRaisesRegex(ValueError, 'ORGANIZATION_RETENTION_PREVIEW_CHANGED'):
            retain_compiled_claims(changed, **args)
        self.assertIsNone(archive.db.execute("SELECT 1 FROM main.sqlite_master WHERE name='organization_claims_v1'").fetchone())
        receipt = retain_compiled_claims(raw, **args)
        self.assertEqual(receipt.manifest_sha256, preview.manifest_sha256)
        self.assertEqual(receipt.observation_sha256, preview.archive_observation_sha256)
        self.assertFalse(receipt.independently_verified)
        self.assertFalse(receipt.external_authority)
        self.assertEqual(len(archive.history_for(preview.opportunity_key, now=NOW)), 1)

    def test_newer_observation_invalidates_review_and_does_not_write(self):
        from test_ocds_parties import ArchivedOrganizationProjectionTests
        archive, data, raw, preview, args = self.setup_review()
        later = NOW + timedelta(hours=1)
        data['retrieved_at'] = later.isoformat()
        archive.record([ArchivedOrganizationProjectionTests().observation(data, now=later)])
        args['now'] = later
        with self.assertRaises(ValueError):
            retain_compiled_claims(raw, **args)
        self.assertIsNone(archive.db.execute("SELECT 1 FROM main.sqlite_master WHERE name='organization_claims_v1'").fetchone())
        self.assertEqual(len(archive.history_for(preview.opportunity_key, now=later)), 2)
        self.assertFalse(archive.db.in_transaction)
