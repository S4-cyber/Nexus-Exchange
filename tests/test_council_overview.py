import unittest
from tk_case import NativeTkCase

from nexus_exchange.council_overview import CouncilOverview, overview_values


def sample():
    return {
        "criteria": [{"state": state} for state in (
            "LOCAL_CHECK_FITS", "LOCAL_CHECK_FAILS", "UNRESOLVED",
            "LOCAL_CHECK_FITS", "UNRESOLVED")],
        "referenced": 3, "total": 17, "unknown": 4,
        "independently_verified_count": 0, "source_hold": "SOURCE_REVIEW_REQUIRED",
    }


class CouncilOverviewTests(NativeTkCase):
    def test_counts_and_hold_never_imply_authority(self):
        values = overview_values(sample())
        self.assertEqual(values, ("2 fit / 1 fail / 2 unresolved", "3/17 noted; 4 unknown",
                                 "0 independently verified", "SOURCE_REVIEW_REQUIRED"))
        row = sample()
        row["source_hold"] = None
        self.assertEqual(overview_values(row)[-1], "No local source hold; not clearance")

    def test_unexpected_state_or_verification_fails_closed(self):
        for key, value in (("independently_verified_count", 1), ("referenced", True),
                           ("unknown", 18), ("source_hold", "approved"),
                           ("criteria", [{"state": "PASS"}] * 5)):
            row = sample()
            row[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                overview_values(row)

    def test_native_strip_clear_and_invalid_refresh(self):
        import tkinter as tk
        from tkinter import ttk
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("Native display unavailable")
        self.addCleanup(root.destroy)
        root.geometry("850x650")
        anchor = ttk.Frame(root)
        anchor.pack(fill="both", expand=True)
        strip = CouncilOverview(root, before=anchor)
        strip.display(sample())
        root.update()
        self.assertTrue(strip.frame.winfo_ismapped())
        self.assertEqual(strip.values[0].cget("text"), "2 fit / 1 fail / 2 unresolved")
        self.assertEqual(strip.values[2].cget("text"), "0 independently verified")
        strip.clear()
        root.update()
        self.assertFalse(strip.frame.winfo_ismapped())
        self.assertTrue(all(label.cget("text") == "" for label in strip.values))
        strip.display(sample())
        bad = sample()
        bad["source_hold"] = "approved"
        with self.assertRaises(ValueError):
            strip.display(bad)
        root.update()
        self.assertFalse(strip.frame.winfo_ismapped())
        self.assertTrue(all(label.cget("text") == "" for label in strip.values))


if __name__ == "__main__":
    unittest.main()
