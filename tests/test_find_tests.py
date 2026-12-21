import tempfile
import unittest
from pathlib import Path

from tools.find_tests import find


class FindTests(unittest.TestCase):
    def test_matches_symbols_without_import_or_including_quoted_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "test_one.py").write_text(
                "raise RuntimeError('secret_example')\ndef test_fee_boundary(): pass\n", encoding="utf8")
            (root / "test_fee.py").write_text("def test_other(): pass\n", encoding="utf8")
            (root / "other.py").write_text("def test_fee_boundary(): pass\n", encoding="utf8")
            self.assertEqual(find(root, "fee boundary"), ["test_one"])
            self.assertEqual(find(root, "fee"), ["test_fee", "test_one"])
            self.assertEqual(find(root, "secret_example"), [])
            self.assertEqual(find(root, "FEE-boundary"), ["test_one"])

    def test_results_are_bounded_and_bad_queries_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i in range(8):
                (root / f"test_record_{i}.py").write_text("def test_load(): pass\n", encoding="utf8")
            self.assertEqual(find(root, "record"), [f"test_record_{i}" for i in range(5)])
            for invalid in ("", "***/", "x" * 300):
                with self.assertRaises(ValueError):
                    find(root, invalid)
