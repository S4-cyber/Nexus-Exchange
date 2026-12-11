import unittest
from nexus_exchange.ocds_identity import release_identity

class IdentityTests(unittest.TestCase):
    def test_scope(self):
        r={"ocid":"ocds-test-1","id":"release-1"}
        self.assertEqual(release_identity("publisher",r),release_identity("publisher",dict(r,title="new")))
        self.assertNotEqual(release_identity("publisher",r),release_identity("other",r))
        self.assertNotEqual(release_identity("publisher",r),release_identity("publisher",dict(r,id="release-2")))
    def test_invalid(self):
        for r in ({}, {"ocid":"x","id":"#bad"},{"ocid":True,"id":"a"}):
            with self.assertRaises(ValueError):
                release_identity("publisher",r)

    def test_reject_hidden_invalid_identity_components(self):
        import json

        for field in ('publisher', 'ocid', 'id'):
            for suffix in (' ', '\x7f', '\ud800', '\udfff'):
                parts = dict(publisher='publisher', ocid='ocds-test-1', id='release-1')
                parts[field] += suffix
                # JSON permits escaped lone surrogates; hashing must not hide them.
                parts = json.loads(json.dumps(parts))
                publisher = parts.pop('publisher')
                with self.subTest(field=field, suffix=repr(suffix)), self.assertRaises(ValueError):
                    release_identity(publisher, parts)

    def test_valid_identity_digest_unchanged(self):
        import hashlib
        import json

        for publisher, ocid, release_id in (
            ('publisher', 'ocds-test-1', 'release-1'),
            ('Caf\u00e9', 'ocds-\u6771\u4eac', 'release \U0001f680'),
            ('p' * 256, 'o' * 256, 'r' * 256),
        ):
            with self.subTest(publisher=publisher):
                expected = hashlib.sha256(json.dumps(
                    [publisher, ocid, release_id], ensure_ascii=True,
                    separators=(',', ':')).encode()).hexdigest()
                self.assertEqual(release_identity(publisher, dict(ocid=ocid, id=release_id)), expected)

    def test_malformed_release_identity_cannot_be_hidden_by_mapping_or_newer_snapshot(self):
        from nexus_exchange.ocds_adapter import map_active_tender
        from nexus_exchange.ocds_snapshots import select_snapshots

        old = dict(ocid='ocds-test-1', id='release-1', date='2026-01-01T00:00:00Z',
                   tender=dict(status='active', title='Fixture',
                               tenderPeriod=dict(endDate='2026-02-01T00:00:00Z'),
                               value=dict(amount=100, currency='USD')))
        newest = dict(old, id='release-2', date='2026-01-02T00:00:00Z')
        for suffix in (' ', '\x7f', '\ud800', '\udfff'):
            malformed = dict(old, id=old['id'] + suffix)
            with self.subTest(suffix=repr(suffix), path='map'), self.assertRaises(ValueError):
                map_active_tender('publisher', malformed, 'https://example.org/data', '2026-01-03T00:00:00Z')
            for batch in ((malformed, newest), (newest, malformed)):
                with self.subTest(suffix=repr(suffix), path='select'), self.assertRaises(ValueError):
                    select_snapshots('publisher', batch)
        self.assertEqual(select_snapshots('publisher', [old, newest]), (newest,))
        self.assertEqual(map_active_tender('publisher', newest, 'https://example.org/data',
                         '2026-01-03T00:00:00Z').release_key, release_identity('publisher', newest))
