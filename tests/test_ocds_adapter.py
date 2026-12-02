import unittest
from decimal import Decimal
from nexus_exchange.ocds_adapter import map_active_tender

class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.r = dict(ocid="ocds-test-1", id="r1", date="2026-01-01T00:00:00Z",
            tender=dict(status="active", title="Synthetic tender",
            tenderPeriod=dict(endDate="2026-02-01T00:00:00Z"),
            value=dict(amount=Decimal("100.25"),currency="USD")))
    def run_map(self):
        return map_active_tender("test",self.r,"https://example.org/data","2026-01-02T00:00:00Z")
    def test_mapping(self):
        self.assertEqual(self.run_map().opportunity.amount,Decimal("100.25"))
    def test_inactive(self):
        self.r["tender"]["status"]="cancelled"
        with self.assertRaises(ValueError): self.run_map()
    def test_expired(self):
        self.r["tender"]["tenderPeriod"]["endDate"]="2026-01-01T00:00:00Z"
        with self.assertRaises(ValueError): self.run_map()
    def test_float(self):
        self.r["tender"]["value"]["amount"]=100.25
        with self.assertRaises(ValueError): self.run_map()
    def test_future(self):
        self.r["date"]="2026-01-03T00:00:00Z"
        with self.assertRaises(ValueError): self.run_map()

    def test_integer_amount(self):
        self.r["tender"]["value"]["amount"]=100
        self.assertEqual(self.run_map().opportunity.amount,Decimal("100"))

    def test_out_of_bounds_amount_rejected_before_fixed_point_expansion(self):
        from unittest.mock import patch
        for amount in (Decimal("1E+1000"), Decimal("1E-1000"),
                       Decimal("0E-1000"), Decimal("-0"), Decimal("-1"),
                       Decimal("1000000000000"), Decimal("1.00000"),
                       10**1000):
            with self.subTest(amount=amount), patch(
                "nexus_exchange.ocds_adapter.format", create=True, wraps=format
            ) as render:
                self.r["tender"]["value"]["amount"] = amount
                with self.assertRaises(ValueError):
                    self.run_map()
                render.assert_not_called()

    def test_valid_amount_boundaries_preserve_exact_values(self):
        for amount in (0, 999999999999, Decimal("999999999999.9999"),
                       Decimal("0.0001"), Decimal("1E+11"), Decimal("0E+1000")):
            with self.subTest(amount=amount):
                self.r["tender"]["value"]["amount"] = amount
                self.assertEqual(self.run_map().opportunity.amount, Decimal(amount))

    def test_nonfinite_amounts_rejected(self):
        for amount in (Decimal("Infinity"), Decimal("-Infinity"),
                       Decimal("NaN"), Decimal("sNaN")):
            with self.subTest(amount=amount):
                self.r["tender"]["value"]["amount"] = amount
                with self.assertRaises(ValueError):
                    self.run_map()
