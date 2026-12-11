"""Owned synthetic manifests, not actual counterparty or commercial data."""
import json
import unittest
from datetime import datetime, timezone
from hashlib import sha256
from unittest.mock import patch

from nexus_exchange.atlas_manifest import FORMAT, SCOUT_FORMAT, MAX_BYTES, review_manifest
from nexus_exchange.scout import normalize

NOW = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)
CODES = [{"scheme": "CPV", "code": "30200000"}]


def party(identifier, role="supplier", **changes):
    raw = dict(scheme="EXAMPLE", identifier=identifier, name="Synthetic " + identifier,
               roles=[role], classifications=CODES, regions=["US-CA"], currency="USD",
               capacity="2000", source_url="https://example.org/registry",
               observed_at=NOW.isoformat())
    raw.update(changes)
    return raw


def manifest(**changes):
    raw = dict(format=FORMAT, opportunity=dict(source="example", external_id="test-1",
        title="Synthetic review", source_url="https://example.org/notice",
        retrieved_at=NOW.isoformat(), deadline="2026-12-01T12:00:00Z",
        currency="USD", amount="1000"), buyer=party("buyer", "buyer"),
        suppliers=[party("held", capacity="999"), party("eligible")],
        classifications=CODES, region="US-CA")
    raw.update(changes)
    return raw


def encode(value):
    return json.dumps(value, separators=(",", ":")).encode("utf-8")


class AtlasManifestTests(unittest.TestCase):
    def review(self, raw):
        return review_manifest(raw, now=NOW, halted=False)

    def test_exact_provenance_and_held_rows(self):
        raw = encode(manifest())
        report = self.review(raw)
        self.assertEqual(report.manifest_sha256, sha256(raw).hexdigest())
        self.assertEqual(report.evaluated_at, NOW)
        self.assertEqual(report.opportunity.source_url, "https://example.org/notice")
        self.assertEqual(report.buyer.identifier, "buyer")
        self.assertEqual(report.classifications, (("CPV", "30200000"),))
        self.assertEqual(report.region, "US-CA")
        self.assertEqual([r.supplier.identifier for r in report.rows], ["eligible", "held"])
        self.assertEqual([r.eligible_for_review for r in report.rows], [True, False])
        self.assertEqual(report.rows[-1].reasons, ("SUPPLIER_CAPACITY_INSUFFICIENT",))
        self.assertFalse(report.independently_verified)
        self.assertFalse(report.external_authority)
        self.assertNotEqual(report.manifest_sha256, self.review(raw + b"\n").manifest_sha256)

    def test_empty_supplier_batch_keeps_declared_scope(self):
        report = self.review(encode(manifest(suppliers=[])))
        self.assertEqual(report.rows, ())
        self.assertEqual(report.buyer.identifier, "buyer")
        self.assertFalse(report.external_authority)

    def test_strict_json_boundary(self):
        good = encode(manifest())
        for raw in (b"", bytearray(good), b" " * (MAX_BYTES + 1), b"\xff",
                    good + b"{}", b"[" * 2000 + b"]" * 2000,
                    good.replace(b'"format":', b'"format":"duplicate","format":', 1),
                    good.replace(b'"capacity":"2000"', b'"capacity":2e3', 1),
                    good.replace(b'"capacity":"2000"', b'"capacity":2000', 1),
                    good.replace(b'"capacity":"2000"', b'"capacity":NaN', 1),
                    good.replace(b'"capacity":"2000"', b'"capacity":"1","capacity":"2000"', 1)):
            with self.subTest(raw_type=type(raw), length=len(raw)), self.assertRaises(ValueError):
                self.review(raw)

    def test_unknown_flags_and_duplicate_supplier_are_rejected(self):
        for data in (manifest(external_authority=True), manifest(format="other"),
                     manifest(suppliers=[party("duplicate"), party("duplicate")]),
                     manifest(suppliers=[party(str(i)) for i in range(101)]),
                     manifest(classifications=[]), manifest(region="unknown")):
            with self.subTest(fields=list(data)), self.assertRaises(ValueError):
                self.review(encode(data))

    def test_halt_precedes_decode(self):
        with patch("nexus_exchange.atlas_manifest.json.loads") as parser:
            for halted in (True, None, 0):
                with self.assertRaises(PermissionError):
                    review_manifest(b"{}", now=NOW, halted=halted)
            parser.assert_not_called()

    def test_held_buyer_and_expired_notice_stay_held(self):
        data = manifest(buyer=party("buyer", "buyer", observed_at="2026-11-29T11:59:59Z"))
        data["opportunity"]["deadline"] = NOW.isoformat()
        report = self.review(encode(data))
        for row in report.rows:
            self.assertFalse(row.eligible_for_review)
            self.assertIn("BUYER_STALE_OBSERVATION", row.reasons)
            self.assertIn("OPPORTUNITY_DEADLINE_PASSED", row.reasons)

class ScoutBoundAtlasTests(unittest.TestCase):
    def setUp(self):
        self.op = normalize(dict(source="sam", external_id="synthetic", title="Saved notice",
            source_url="https://example.org/saved", retrieved_at=NOW.isoformat(),
            deadline="2026-12-01T12:00:00Z", currency=None, amount=None))
        self.scope = ("sam", self.op.key, "a" * 64)
        self.row = dict(source="sam", key=self.op.key, observation_sha256=self.scope[2],
            notice_id="SYNTHETIC", title=self.op.title, source_url=self.op.source_url,
            retrieved_at=NOW.isoformat(), deadline="2026-12-01T12:00:00Z",
            blockers=["CASH_EXPOSURE_UNKNOWN", "OWNER_APPROVAL_REQUIRED", "LATER_UK_EVENT_IN_ARCHIVE"],
            research_candidate=False, execution_eligible=False, external_authority=False, cash_exposure=None)
        self.data = manifest(format=SCOUT_FORMAT)
        self.data.pop("opportunity")

    def lookup(self, source, key, now):
        self.assertEqual((source, key, now), (*self.scope[:2], NOW))
        return dict(format="nexus-scout-history-v1", matched=1, returned=1,
                    truncated=False, leads=[dict(self.row)])

    def review(self, data=None, lookup=None, scope=None):
        return review_manifest(encode(self.data if data is None else data), now=NOW, halted=False,
            scout_scope=self.scope if scope is None else scope, lookup=self.lookup if lookup is None else lookup)

    def test_exact_archive_pin_and_missing_value_preserve_all_holds(self):
        report = self.review()
        self.assertEqual(report.opportunity, self.op)
        self.assertEqual(report.scout_observation_sha256, self.scope[2])
        self.assertEqual(report.scout_blockers, tuple(self.row["blockers"]))
        self.assertFalse(report.external_authority)
        self.assertFalse(report.independently_verified)
        self.assertEqual(len(report.rows), 2)
        for row in report.rows:
            self.assertFalse(row.eligible_for_review)
            self.assertIn("OPPORTUNITY_MISSING_VALUE", row.reasons)
            self.assertIn("SCOUT_LATER_UK_EVENT_IN_ARCHIVE", row.reasons)
            self.assertIn("SCOUT_SCOPE_NOT_VERIFIED", row.reasons)

    def test_empty_suppliers_retain_scope_and_blockers(self):
        report = self.review(dict(self.data, suppliers=[]))
        self.assertEqual(report.rows, ())
        self.assertEqual(report.scout_blockers, tuple(self.row["blockers"]))

    def test_reject_manifest_authority_and_unbound_modes(self):
        for data in (manifest(), dict(self.data, amount="1000"),
                     dict(self.data, opportunity=manifest()["opportunity"]),
                     dict(self.data, scout_scope=list(self.scope))):
            with self.subTest(keys=list(data)), self.assertRaises(ValueError):
                self.review(data)
        with self.assertRaises(ValueError):
            review_manifest(encode(self.data), now=NOW, halted=False)
        with self.assertRaises(ValueError):
            self.review(scope=("sam", self.op.key, "bad"))

    def test_missing_superseded_or_corrupt_archive_projection(self):
        good = self.lookup(*self.scope[:2], NOW)
        for bad in (dict(good, matched=0, returned=0, leads=[]),
                    dict(good, truncated=True),
                    dict(good, leads=[dict(self.row, observation_sha256="b"*64)]),
                    dict(good, leads=[dict(self.row, external_authority=True)]),
                    dict(good, leads=[dict(self.row, notice_id="other")]),
                    dict(good, leads=[dict(self.row, blockers=[])])):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.review(lookup=lambda *_: bad)

    def test_scope_and_blockers_rechecked_before_return(self):
        first = self.lookup(*self.scope[:2], NOW)
        second = dict(first, leads=[dict(self.row, blockers=["OBSERVATION_STALE"])])
        observations = iter((first, second))
        with self.assertRaisesRegex(ValueError, "ATLAS_SCOUT_OBSERVATION_CHANGED"):
            self.review(lookup=lambda *_: next(observations))

    def test_halt_precedes_lookup(self):
        with patch.object(self, "lookup") as lookup:
            with self.assertRaises(PermissionError):
                review_manifest(encode(self.data), now=NOW, halted=True,
                    scout_scope=self.scope, lookup=lookup)
            lookup.assert_not_called()
