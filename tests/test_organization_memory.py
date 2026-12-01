import json
import unittest
from datetime import datetime, timedelta, timezone
from hashlib import sha256

from nexus_exchange.organization_memory import (
    _encode_claims, _decode_claims, retain_compiled_claims,
    recall_compiled_claims, purge_expired_claims,
)

NOW = datetime(2026, 1, 2, tzinfo=timezone.utc)
KEY = 'a' * 64


class ClaimCodecTests(unittest.TestCase):
    def test_canonical_minimal_payload(self):
        claims = ((KEY, 'EXAMPLE', 'buyer'), ('b' * 64, 'EXAMPLE', 'supplier'))
        payload = _encode_claims(claims)
        self.assertEqual(_decode_claims(payload, sha256(payload.encode()).hexdigest()), claims)
        self.assertEqual(_encode_claims(tuple(reversed(claims))), payload)

    def test_invalid_or_duplicate_claims_rejected(self):
        for claims in (((KEY, 'EXAMPLE', 'owner'),), ((KEY, 'bad', 'buyer'),),
                       (('raw identity', 'EXAMPLE', 'buyer'),),
                       ((KEY, 'EXAMPLE', 'buyer'), (KEY, 'EXAMPLE', 'supplier')),
                       ((KEY, 'EXAMPLE', 'buyer'),) * 101):
            with self.subTest(claims=claims), self.assertRaises(ValueError):
                _encode_claims(claims)

    def test_corrupt_or_noncanonical_storage_rejected(self):
        for payload in ('[ ["' + KEY + '", "EXAMPLE", "buyer"] ]', 'null', '[' * 20000):
            with self.subTest(size=len(payload)), self.assertRaises(ValueError):
                _decode_claims(payload, sha256(payload.encode()).hexdigest())
        payload = _encode_claims(((KEY, 'EXAMPLE', 'buyer'),))
        with self.assertRaises(ValueError):
            _decode_claims(payload, '0' * 64)


class OrganizationMemoryTests(unittest.TestCase):
    def setup_archive(self):
        from test_ocds_parties import manifest, ArchivedOrganizationProjectionTests
        from nexus_exchange.opportunity_archive import OpportunityArchive
        m = manifest()
        observation = ArchivedOrganizationProjectionTests().observation(m)
        archive = OpportunityArchive(':memory:')
        self.addCleanup(archive.db.close)
        archive.record([observation])
        return archive, m, observation.opportunity.key

    def retain(self, archive, m, key, now=NOW):
        return retain_compiled_claims(json.dumps(m).encode(), opportunity_key=key,
            archive=archive, now=now, approved=True, halted=False)

    def recall(self, archive, key, receipt, now=NOW):
        return recall_compiled_claims(archive=archive, opportunity_key=key,
            manifest_sha256=receipt.manifest_sha256, now=now, approved=True, halted=False)

    def test_exact_scope_idempotence_and_minimal_claims(self):
        archive, m, key = self.setup_archive()
        receipt = self.retain(archive, m, key)
        self.assertEqual(self.retain(archive, m, key, NOW + timedelta(hours=1)), receipt)
        self.assertEqual(self.recall(archive, key, receipt), receipt)
        self.assertFalse(receipt.independently_verified)
        self.assertFalse(receipt.external_authority)
        self.assertNotIn('private@example.org', repr(receipt))
        self.assertNotIn('Unretained name', repr(receipt))
        self.assertEqual(len(receipt.claims), 2)
        self.assertIsNone(self.recall(archive, '0' * 64, receipt))

    def test_expiration_and_explicit_purge(self):
        archive, m, key = self.setup_archive()
        receipt = self.retain(archive, m, key)
        later = NOW + timedelta(days=30)
        self.assertIsNone(self.recall(archive, key, receipt, later))
        self.assertEqual(purge_expired_claims(archive=archive, now=later,
            approved=True, halted=False), 1)
        self.assertEqual(purge_expired_claims(archive=archive, now=later,
            approved=True, halted=False), 0)

    def test_changed_archive_does_not_recall_old_claims(self):
        from test_ocds_parties import ArchivedOrganizationProjectionTests
        archive, m, key = self.setup_archive()
        receipt = self.retain(archive, m, key)
        later = NOW + timedelta(hours=1)
        m['retrieved_at'] = later.isoformat()
        archive.record([ArchivedOrganizationProjectionTests().observation(m, now=later)])
        self.assertIsNone(self.recall(archive, key, receipt, later))
        newer = self.retain(archive, m, key, later)
        self.assertNotEqual(newer.observation_sha256, receipt.observation_sha256)

    def test_denied_or_unmatched_input_never_creates_table(self):
        archive, m, key = self.setup_archive()
        for approved, halted in ((None, False), (1, False), (True, None), (True, True)):
            with self.assertRaises(PermissionError):
                retain_compiled_claims(None, opportunity_key=None, archive=None,
                    now=None, approved=approved, halted=halted)
        m['releases'][0]['tender']['title'] = 'changed'
        with self.assertRaises(ValueError):
            self.retain(archive, m, key)
        self.assertIsNone(archive.db.execute("SELECT name FROM main.sqlite_master WHERE name='organization_claims_v1'").fetchone())

    def test_tampered_payload_fails_closed(self):
        archive, m, key = self.setup_archive()
        receipt = self.retain(archive, m, key)
        archive.db.execute("UPDATE main.organization_claims_v1 SET claims_json='[]'")
        with self.assertRaises(ValueError):
            self.recall(archive, key, receipt)

    def test_recall_in_existing_transaction_does_not_write(self):
        archive, m, key = self.setup_archive()
        receipt = self.retain(archive, m, key)
        archive.db.execute('BEGIN')
        self.assertEqual(self.recall(archive, key, receipt), receipt)
        self.assertTrue(archive.db.in_transaction)
        archive.db.execute('ROLLBACK')
