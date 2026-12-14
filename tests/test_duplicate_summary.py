import unittest
from nexus_exchange.duplicate_summary import duplicate_metrics, verify_duplicate_metrics


class DuplicateSummaryTests(unittest.TestCase):
    def test_exact_groups_exclude_key_and_emit_only_counts(self):
        rows = {"a": ("secret", "a", "X"), "b": ("secret", "b", "X"),
                "c": ("secret", "c", "x"), "d": ("secret", "d", "X"),
                "e": (" secret", "e", "X")}
        output = duplicate_metrics(rows, 1, lambda: None)
        expected = {"distinct_groups": "3", "duplicate_groups": "1",
                    "duplicate_rows": "3", "largest_group": "3",
                    "redundant_rows": "2", "total_rows": "5"}
        self.assertEqual(output, {k: (k, v) for k, v in expected.items()})
        self.assertNotIn("secret", repr(output))
        self.assertTrue(verify_duplicate_metrics(rows, 1, output, lambda: None))
        self.assertEqual(duplicate_metrics(dict(reversed(list(rows.items()))), 1, lambda: None), output)

    def test_no_duplicates_and_forged_results(self):
        rows = {"1": ("1", ""), "2": ("2", " "), "3": ("3", "A")}
        output = duplicate_metrics(rows, 0, lambda: None)
        self.assertEqual(output["duplicate_groups"], ("duplicate_groups", "0"))
        self.assertEqual(output["largest_group"], ("largest_group", "1"))
        self.assertTrue(verify_duplicate_metrics(rows, 0, output, lambda: None))
        for key in output:
            changed = dict(output, **{key: (key, "999")})
            self.assertFalse(verify_duplicate_metrics(rows, 0, changed, lambda: None))
        self.assertFalse(verify_duplicate_metrics(rows, 0, dict(output, extra=("extra", "1")), lambda: None))

    def test_halt_propagates_in_producer_and_verifier(self):
        rows = {"a": ("a", "X"), "b": ("b", "X")}
        output = duplicate_metrics(rows, 0, lambda: None)
        def stopped():
            raise PermissionError("halt")
        with self.assertRaises(PermissionError):
            duplicate_metrics(rows, 0, stopped)
        with self.assertRaises(PermissionError):
            verify_duplicate_metrics(rows, 0, output, stopped)
