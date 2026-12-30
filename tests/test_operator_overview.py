import unittest
from tk_case import NativeTkCase
from copy import deepcopy

from nexus_exchange.operator_overview import history_values, OperatorOverview


def history(*rows, truncated=False):
    return {'rows': list(rows), 'truncated': truncated}


def row(key, *, ack=None, pinned=True):
    return {'draft': {'draft_id': key}, 'state': 'DRAFT_ONLY' if ack is None else
            'LOCALLY_ACKNOWLEDGED_DRAFT_ONLY', 'acknowledged_at': ack,
            'supplier_scope_pinned': pinned}


class OperatorOverviewTests(NativeTkCase):
    def test_counts_only_displayed_rows_and_marks_truncation(self):
        result = history(row('a'), row('b', ack='timestamp'), row('c', pinned=False), truncated=True)
        before = deepcopy(result)
        self.assertEqual(history_values(result), ('3 (limited)', '2', '1', '1'))
        self.assertEqual(result, before)
        self.assertEqual(history_values(history()), ('0', '0', '0', '0'))

    def test_duplicate_or_inconsistent_state_fails_closed(self):
        for result in (history(row('a'), row('a')),
                       history(dict(row('b'), state='SENT')),
                       history(dict(row('b'), state='LOCALLY_ACKNOWLEDGED_DRAFT_ONLY')),
                       history(dict(row('b', ack='timestamp'), state='DRAFT_ONLY')),
                       history(dict(row('b'), supplier_scope_pinned=1)),
                       history(dict(row('b'), acknowledged_at=0)),
                       history({}, truncated=False), history(truncated=1)):
            with self.subTest(result=result), self.assertRaises(ValueError):
                history_values(result)

    def test_native_refresh_and_invalid_refresh_clears(self):
        import tkinter as tk
        from tkinter import ttk
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest('Native display unavailable')
        self.addCleanup(root.destroy)
        anchor = ttk.Frame(root)
        anchor.pack(fill='both', expand=True)
        strip = OperatorOverview(root, before=anchor)
        strip.display(history(row('a')))
        root.update()
        self.assertTrue(strip.frame.winfo_ismapped())
        self.assertEqual([label.cget('text') for label in strip.values], ['1', '1', '0', '0'])
        with self.assertRaises(ValueError):
            strip.display(history(row('a'), row('a')))
        root.update()
        self.assertFalse(strip.frame.winfo_ismapped())
        self.assertEqual([label.cget('text') for label in strip.values], [''] * 4)
        strip.display(history())
        root.update()
        self.assertTrue(strip.frame.winfo_ismapped())
        strip.clear()
        root.update()
        self.assertFalse(strip.frame.winfo_ismapped())


if __name__ == '__main__':
    unittest.main()
