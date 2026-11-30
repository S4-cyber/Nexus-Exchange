import json
import unittest
from datetime import datetime, timedelta, timezone
from hashlib import sha256

from nexus_exchange.local_import import FORMAT, MAX_BYTES
from nexus_exchange.ocds_parties import inspect_organizations, inspect_archived_organizations
from nexus_exchange.opportunity_archive import OpportunityArchive, _encode
from nexus_exchange.pipeline import evaluate_snapshots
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


class ArchivedOrganizationProjectionTests(unittest.TestCase):
    def observation(self, m, now=NOW):
        return evaluate_snapshots(m["publisher"], m["releases"], m["source_url"],
                                  m["retrieved_at"], now=now, halted=False)[0].observation

    def inspect(self, m, archive, key, now=NOW):
        return inspect_archived_organizations(json.dumps(m).encode(),
            opportunity_key=key, archive=archive, now=now, halted=False)

    def test_exact_normalized_observation_and_no_write(self):
        m = manifest()
        observation = self.observation(m)
        with OpportunityArchive(":memory:") as archive:
            archive.record([observation])
            row = self.inspect(m, archive, observation.opportunity.key)
            self.assertEqual(row.archive_observation_sha256,
                             sha256(_encode(observation)[2].encode()).hexdigest())
            self.assertIn("PARTY_CLAIMS_NOT_ARCHIVED", row.holds)
            self.assertIn("SOURCE_ASSERTED_ORGANIZATIONS_ONLY", row.holds)
            self.assertFalse(row.independently_verified)
            self.assertFalse(row.external_authority)
            self.assertEqual(len(archive.recent(now=NOW)), 1)
            unbound, = inspect_organizations(json.dumps(m).encode(), now=NOW, halted=False)
            self.assertIsNone(unbound.archive_observation_sha256)

    def test_missing_or_changed_saved_normalized_observation_fails_closed(self):
        m = manifest()
        observation = self.observation(m)
        key = observation.opportunity.key
        with OpportunityArchive(":memory:") as archive:
            with self.assertRaisesRegex(ValueError, "MISSING_OR_CHANGED"):
                self.inspect(m, archive, key)
            archive.record([observation])
            for field, value in (("title", "Changed title"), ("value", {"amount": 101, "currency": "USD"})):
                changed = manifest()
                changed["releases"][0]["tender"][field] = value
                with self.subTest(field=field), self.assertRaisesRegex(ValueError, "MISSING_OR_CHANGED"):
                    self.inspect(changed, archive, key)
            changed = manifest()
            changed["source_url"] = "https://example.org/other"
            with self.assertRaisesRegex(ValueError, "MISSING_OR_CHANGED"):
                self.inspect(changed, archive, key)
            with self.assertRaisesRegex(ValueError, "NOT_IN_MANIFEST"):
                self.inspect(m, archive, "0" * 64)
            self.assertEqual(len(archive.recent(now=NOW)), 1)

    def test_newer_saved_retrieval_rejects_old_manifest(self):
        m = manifest()
        observation = self.observation(m)
        later = NOW + timedelta(hours=1)
        newer = manifest()
        newer["retrieved_at"] = later.isoformat()
        with OpportunityArchive(":memory:") as archive:
            archive.record([observation, self.observation(newer, now=later)])
            with self.assertRaisesRegex(ValueError, "MISSING_OR_CHANGED"):
                self.inspect(m, archive, observation.opportunity.key, now=later)
            row = self.inspect(newer, archive, observation.opportunity.key, now=later)
            self.assertEqual(row.retrieved_at, later)

    def test_changed_party_claims_do_not_become_archived_evidence(self):
        m = manifest()
        observation = self.observation(m)
        with OpportunityArchive(":memory:") as archive:
            archive.record([observation])
            original = self.inspect(m, archive, observation.opportunity.key)
            m["releases"][0]["parties"][0] = party("different", "supplier")
            changed = self.inspect(m, archive, observation.opportunity.key)
            self.assertEqual(original.archive_observation_sha256, changed.archive_observation_sha256)
            self.assertNotEqual(original.manifest_sha256, changed.manifest_sha256)
            self.assertNotEqual(original.claims, changed.claims)
            self.assertIn("PARTY_CLAIMS_NOT_ARCHIVED", changed.holds)
            self.assertFalse(changed.independently_verified)
            self.assertFalse(changed.external_authority)

    def test_halt_precedes_archive_and_manifest_access(self):
        for halted in (True, None, 0):
            with self.subTest(halted=halted), self.assertRaises(PermissionError):
                inspect_archived_organizations(None, opportunity_key=None,
                    archive=None, now=None, halted=halted)
        with self.assertRaisesRegex(ValueError, "INVALID_COMPILED_ARCHIVE_SCOPE"):
            inspect_archived_organizations(None, opportunity_key="0" * 64,
                archive=None, now=NOW, halted=False)
