import unittest
from itertools import permutations
from nexus_exchange.ocds_snapshots import select_snapshots

class SnapshotTests(unittest.TestCase):
    def test_latest_cancelled_preserved(self):
        a=dict(ocid="x",id="1",date="2026-01-01T00:00:00Z",tender={"status":"active"})
        b=dict(a,id="2",date="2026-01-02T00:00:00Z",tender={"status":"cancelled"})
        self.assertEqual(select_snapshots("p",[b,a]),(b,))
    def test_conflicting_identity(self):
        a=dict(ocid="x",id="1",date="2026-01-01T00:00:00Z")
        with self.assertRaises(ValueError): select_snapshots("p",[a,dict(a,title="changed")])
    def test_tied_time(self):
        a=dict(ocid="x",id="1",date="2026-01-01T00:00:00Z")
        with self.assertRaises(ValueError): select_snapshots("p",[a,dict(a,id="2")])

    def test_historical_tie_rejected_in_every_input_order(self):
        a=dict(ocid="x",id="1",date="2026-01-01T00:00:00Z")
        b=dict(a,id="2",date="2025-12-31T19:00:00-05:00")
        newest=dict(a,id="3",date="2026-01-02T00:00:00Z")
        for batch in permutations((a,b,newest)):
            with self.subTest(order=[r["id"] for r in batch]), self.assertRaises(ValueError):
                select_snapshots("p",iter(batch))

    def test_valid_history_and_exact_duplicates_are_order_independent(self):
        a=dict(ocid="x",id="1",date="2026-01-01T00:00:00Z")
        newest=dict(a,id="2",date="2026-01-02T00:00:00Z",tender={"status":"cancelled"})
        other=dict(a,ocid="y")
        for batch in permutations((a,newest,other,dict(a))):
            with self.subTest(order=[(r["ocid"],r["id"]) for r in batch]):
                self.assertEqual(select_snapshots("p",iter(batch)),(newest,other))

    def test_type_and_decimal_precision_conflicts_rejected_in_every_order(self):
        from decimal import Decimal
        for left, right in ((1, True), (1, 1.0), (1, Decimal("1")),
                            (Decimal("1"), Decimal("1.00000")),
                            (Decimal("0"), Decimal("-0"))):
            a = dict(ocid="x", id="1", date="2026-01-01T00:00:00Z",
                     tender={"value": {"amount": left}})
            b = dict(a, tender={"value": {"amount": right}})
            newest = dict(a, id="2", date="2026-01-02T00:00:00Z")
            for batch in permutations((a, b, newest)):
                with self.subTest(left=repr(left), right=repr(right),
                                  order=[r["id"] for r in batch]):
                    with self.assertRaises(ValueError):
                        select_snapshots("p", batch)

    def test_nested_exact_duplicates_ignore_object_key_order(self):
        from decimal import Decimal
        a = dict(ocid="x", id="1", date="2026-01-01T00:00:00Z",
                 tender={"items": [{"id": "i", "quantity": Decimal("1.00")}],
                         "status": "active"})
        b = dict(a, tender={"status": "active",
                            "items": [{"quantity": Decimal("1.00"), "id": "i"}]})
        for batch in ((a, b), (b, a)):
            self.assertEqual(select_snapshots("p", batch), (a,))
        c = dict(a, tender={"items": [{"id": "i", "quantity": 1}],
                            "status": "active"})
        with self.assertRaises(ValueError):
            select_snapshots("p", (a, c))

    def test_cyclic_duplicate_is_not_an_exact_json_snapshot(self):
        a = dict(ocid="x", id="1", date="2026-01-01T00:00:00Z")
        a["extra"] = a
        with self.assertRaises(ValueError):
            select_snapshots("p", (a, a))
