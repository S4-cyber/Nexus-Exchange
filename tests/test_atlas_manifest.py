"""Owned synthetic manifests, not actual counterparty or commercial data."""
import json
import unittest
from datetime import datetime, timezone
from hashlib import sha256
from unittest.mock import patch

from nexus_exchange.atlas_manifest import FORMAT, MAX_BYTES, review_manifest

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
