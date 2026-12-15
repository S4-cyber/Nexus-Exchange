import unittest
from decimal import Decimal
from unittest.mock import patch

from nexus_exchange.decimal_amount import amount_text


class DecimalAmountTests(unittest.TestCase):
    def test_valid_boundaries_preserve_fixed_point(self):
        for text, expected in (("0", "0"), ("0.0000", "0.0000"),
                               ("0E+100000000", "0"), ("1E+11", "100000000000"),
                               ("999999999999.9999", "999999999999.9999"),
                               ("0.0001", "0.0001"), ("1.2300", "1.2300")):
            with self.subTest(text=text):
                self.assertEqual(amount_text(Decimal(text)), expected)

    def test_invalid_decimal_rejected_before_rendering(self):
        for text in ("1E+100000000", "1E-100000000", "0E-100000000",
                     "1000000000000", "1.00000", "-0", "-1",
                     "NaN", "sNaN", "Infinity", "-Infinity"):
            with self.subTest(text=text), patch("builtins.format") as render:
                with self.assertRaises(ValueError):
                    amount_text(Decimal(text))
                render.assert_not_called()

    def test_only_exact_decimal_accepted(self):
        class OtherDecimal(Decimal):
            pass
        for value in (True, 1, 1.0, "1", None, OtherDecimal("1")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                amount_text(value)
