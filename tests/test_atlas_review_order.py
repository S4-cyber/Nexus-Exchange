"""Qualification ordering never turns an unverified declaration into authority."""
import unittest
from datetime import datetime, timezone
from itertools import permutations

from nexus_exchange.atlas import normalize_party, qualify_suppliers
from nexus_exchange.scout import normalize

NOW = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)
CODES = [{"scheme": "CPV", "code": "30200000"}]


def party(identifier, role="supplier", **changes):
    raw = dict(scheme="EXAMPLE", identifier=identifier, name="Synthetic " + identifier,
               roles=[role], classifications=CODES, regions=["US-CA"],
               currency="USD", capacity="2000", source_url="https://example.org/registry",
               observed_at="2026-11-30T12:00:00Z")
    raw.update(changes)
    return raw


def match(suppliers, **changes):
    args = dict(classifications=CODES, region="US-CA", now=NOW, halted=False)
    args.update(changes)
    opportunity = normalize(dict(source="example", external_id="tender-1",
        title="Synthetic opportunity", source_url="https://example.org/tender",
        retrieved_at=NOW.isoformat(), deadline="2026-12-01T12:00:00Z",
        currency="USD", amount="1000"))
    return qualify_suppliers(opportunity, party("buyer", role="buyer"), list(suppliers), **args)


class AtlasReviewOrderTests(unittest.TestCase):
    def test_eligible_before_held_and_newest_first(self):
        older = party("older", observed_at="2026-11-30T10:00:00Z")
        newer = party("newer", observed_at="2026-11-30T11:00:00Z")
        held = party("held", capacity="999")
        for batch in permutations([older, newer, held]):
            rows = match(batch)
            self.assertEqual([row.supplier.identifier for row in rows],
                             ["newer", "older", "held"])
            self.assertEqual([row.eligible_for_review for row in rows], [True, True, False])
            self.assertEqual(rows[-1].reasons, ("SUPPLIER_CAPACITY_INSUFFICIENT",))

    def test_ties_and_held_rows_have_stable_identity_order(self):
        a = party("a", observed_at="2026-11-30T04:00:00-08:00")
        b = party("b")
        c = party("c", observed_at="2026-11-30T13:00:00Z")
        d = party("d", regions=["US-NY"])
        expected = sorted([a, b], key=lambda p: normalize_party(p).key) + sorted(
            [c, d], key=lambda p: normalize_party(p).key)
        for batch in permutations([a, b, c, d]):
            rows = match(batch)
            self.assertEqual([r.supplier.identifier for r in rows],
                             [p["identifier"] for p in expected])
            self.assertFalse(any(r.eligible_for_review for r in rows[2:]))

    def test_stale_and_future_claims_never_promoted(self):
        rows = match([party("stale", observed_at="2026-11-29T11:59:59Z"),
                      party("fresh"), party("future", observed_at="2026-11-30T12:00:01Z")])
        self.assertEqual(rows[0].supplier.identifier, "fresh")
        reasons = {row.supplier.identifier: row.reasons for row in rows}
        self.assertIn("SUPPLIER_STALE_OBSERVATION", reasons["stale"])
        self.assertIn("SUPPLIER_FUTURE_OBSERVATION", reasons["future"])

    def test_empty_batch_and_halt(self):
        self.assertEqual(match([]), ())
        with self.assertRaises(PermissionError):
            match([{}], halted=True)
