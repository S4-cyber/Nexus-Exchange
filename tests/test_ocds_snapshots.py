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
