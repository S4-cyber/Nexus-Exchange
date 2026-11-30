import json
import unittest
from datetime import datetime, timedelta, timezone
from hashlib import sha256

from nexus_exchange.local_import import FORMAT, MAX_BYTES
from nexus_exchange.ocds_parties import inspect_organizations
from nexus_exchange.ocds_identity import release_identity
from nexus_exchange.atlas import normalize_party

NOW = datetime(2026, 1, 2, tzinfo=timezone.utc)


def party(identifier, role):
    return dict(id=identifier, roles=[role], name="Unretained name",
                identifier=dict(scheme="EXAMPLE", id=identifier),
                contactPoint={"email": "private@example.org"})


def manifest():
    return dict(format=FORMAT, publisher="test-publisher",
        source_url="https://example.org/data", retrieved_at="2026-01-02T00:00:00Z",
        releases=[dict(ocid="ocds-test-1", id="compiled-1",
            date="2026-01-01T00:00:00Z", tag=["compiled"], buyer={"id": "b"},
            parties=[party("s", "supplier"), party("b", "buyer")],
            tender=dict(status="active", title="Example tender",
                value=dict(amount=100, currency="USD"),
                tenderPeriod=dict(endDate="2026-02-01T00:00:00Z")))])


class OrganizationProjectionTests(unittest.TestCase):
    def review(self, m, now=NOW):
        return inspect_organizations(json.dumps(m).encode(), now=now, halted=False)

    def test_exact_provenance_and_atlas_identity_without_contact_data(self):
        m = manifest()
        raw = json.dumps(m).encode()
        row, = inspect_organizations(raw, now=NOW, halted=False)
        self.assertEqual(row.manifest_sha256, sha256(raw).hexdigest())
        self.assertEqual(row.release_key, release_identity(m["publisher"], m["releases"][0]))
        self.assertEqual(row.source_url, m["source_url"])
        self.assertEqual(row.retrieved_at, NOW)
        self.assertEqual(row.published_at, NOW - timedelta(days=1))
        self.assertEqual([c.role for c in row.claims], ["buyer", "supplier"])
        expected = normalize_party(dict(scheme="EXAMPLE", identifier="b", name="Example",
            roles=["buyer"], classifications=[{"scheme":"CPV","code":"30200000"}],
            regions=["US"], currency="USD", capacity="1", source_url=m["source_url"],
            observed_at=m["retrieved_at"]))
        self.assertEqual(row.claims[0].organization_key, expected.key)
        self.assertNotIn("private@example.org", repr(row))
        self.assertNotIn("Unretained name", repr(row))
        self.assertFalse(row.independently_verified)
        self.assertFalse(row.external_authority)
        self.assertEqual(row.holds, ("SOURCE_ASSERTED_ORGANIZATIONS_ONLY",))
        reordered = manifest()
        reordered["releases"][0]["parties"].reverse()
        new, = self.review(reordered)
        self.assertEqual(new.claims, row.claims)
        self.assertNotEqual(new.manifest_sha256, row.manifest_sha256)

    def test_only_latest_selected_snapshot_and_staleness(self):
        m = manifest()
        old = m["releases"][0]
        new = dict(old, id="compiled-2", date="2026-01-01T12:00:00Z",
                   parties=[party("b", "buyer"), party("new", "supplier")])
        m["releases"].append(new)
        row, = self.review(m, NOW + timedelta(days=2))
        self.assertEqual(row.release_key, release_identity(m["publisher"], new))
        self.assertEqual(row.claims[1].organization_key,
                         sha256(b'["EXAMPLE","new"]').hexdigest())
        self.assertIn("OPPORTUNITY_STALE_OBSERVATION", row.holds)

    def test_missing_and_conflicting_roles_are_held(self):
        m = manifest()
        release = m["releases"][0]
        release["buyer"] = {"id": "not-a-party"}
        row, = self.review(m)
        self.assertEqual([c.role for c in row.claims], ["supplier"])
        self.assertIn("BUYER_LINK_MISSING", row.holds)
        release["buyer"] = {"id": "b"}
        release["parties"][1]["roles"].append("supplier")
        del release["parties"][0]["identifier"]
        row, = self.review(m)
        self.assertEqual([c.role for c in row.claims], ["buyer"])
        self.assertIn("BUYER_SUPPLIER_ROLE_CONFLICT", row.holds)
        self.assertIn("PARTY_REGISTRY_ID_MISSING", row.holds)
        self.assertIn("SUPPLIER_DECLARATION_MISSING", row.holds)

    def test_duplicate_and_malformed_declarations_fail_closed(self):
        p = party("s", "supplier")
        for parties in ([p,p], [p,dict(p,id="other")],
                        [dict(p,roles=["supplier","supplier"])], [{}]*101,
                        [dict(p,identifier={"scheme":"bad","id":"s"})]):
            m = manifest()
            m["releases"][0]["parties"] = parties
            with self.subTest(parties=parties), self.assertRaises(ValueError):
                self.review(m)

    def test_manifest_validation_and_halt(self):
        raw = json.dumps(manifest()).encode()
        for bad in (raw.replace(b'"compiled"', b'"tenderUpdate"'),
                    raw.replace(b'"amount": 100', b'"amount": 100, "amount": 200'),
                    b"x"*(MAX_BYTES+1), bytearray(raw), b"\xff"):
            with self.subTest(kind=type(bad)), self.assertRaises(ValueError):
                inspect_organizations(bad, now=NOW, halted=False)
        for halted in (True, None, 0):
            with self.subTest(halted=halted), self.assertRaises(PermissionError):
                inspect_organizations(None, now=None, halted=halted)
