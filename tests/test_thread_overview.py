import unittest
from tk_case import NativeTkCase

from nexus_exchange.thread_overview import thread_values, ThreadOverview


def snapshot(*kinds):
    return {'events': [{'sequence': i, 'kind': kind} for i, kind in enumerate(kinds, 1)],
            'delivery_verified': False, 'reply_authenticated': False, 'commitment_enabled': False}


class ThreadOverviewTests(NativeTkCase):
    def test_absent_is_not_empty(self):
        self.assertEqual(thread_values(None), ('No saved thread', '—', '—', '—'))
        self.assertEqual(thread_values(snapshot()), ('0', '0', '0', 'No simulated reply'))

    def test_latest_reply_and_followup(self):
        self.assertEqual(thread_values(snapshot('SIMULATED_REPLY', 'LOCAL_EVIDENCE_DECLARATION')),
                         ('2', '1', '0', 'Latest reply has no recorded follow-up'))
        self.assertEqual(thread_values(snapshot('SIMULATED_REPLY', 'LOCAL_FOLLOWUP_DRAFT')),
                         ('2', '1', '1', 'Follow-up recorded after latest reply'))
        self.assertEqual(thread_values(snapshot('SIMULATED_REPLY', 'LOCAL_FOLLOWUP_DRAFT', 'SIMULATED_REPLY')),
                         ('3', '2', '1', 'Latest reply has no recorded follow-up'))

    def test_invalid_and_capacity(self):
        for bad in (snapshot('SENT'), snapshot(*(['SIMULATED_REPLY'] * 33)),
                    dict(snapshot(), delivery_verified=True),
                    dict(snapshot(), events=[{'sequence': True, 'kind': 'SIMULATED_REPLY'}])):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                thread_values(bad)
        self.assertEqual(thread_values(snapshot(*(['SIMULATED_REPLY'] * 32))),
                         ('32 / 32', '32', '0', 'Latest reply has no recorded follow-up'))

    def test_native_clear_and_invalid_display(self):
        import tkinter as tk
        from tkinter import ttk
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest('Native display unavailable')
        self.addCleanup(root.destroy)
        output = ttk.Frame(root)
        output.pack()
        view = ThreadOverview(root, before=output)
        view.display(snapshot('SIMULATED_REPLY'))
        root.update()
        self.assertTrue(view.frame.winfo_ismapped())
        self.assertEqual(tuple(x.cget('text') for x in view.values), thread_values(snapshot('SIMULATED_REPLY')))
        with self.assertRaises(ValueError):
            view.display(snapshot('SENT'))
        root.update()
        self.assertFalse(view.frame.winfo_ismapped())
        self.assertTrue(all(x.cget('text') == '' for x in view.values))
        view.display(None)
        view.clear()
        self.assertTrue(all(x.cget('text') == '' for x in view.values))


if __name__ == '__main__':
    unittest.main()
