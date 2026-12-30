"""Real Tk owner-thread negative controls; no actual vault or data deletion."""
import tkinter as tk
from tkinter import ttk
from tk_case import NativeTkCase

from nexus_exchange.history_panel import INITIAL, install

AWARD = 'CONT_AWD_FIXTURE'


def report():
    return dict(award_id=AWARD, observations=[
        dict(award_id=AWARD, retrieved_at='2026-12-06T00:00:00+00:00',
             batch_sha256='a'*64, transaction_count=1, coverage='pagination_terminated')],
        transactions=[dict(batch_sha256='a'*64, award_id=AWARD, obligation_cents=-100)],
        snapshot_verified=False, external_authority=False, execution_eligible=False)


class HistoryGenerationTests(NativeTkCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest('Tk display unavailable: ' + str(exc))
        self.addCleanup(self.root.destroy)
        self.root.withdraw()
        self.busy = False
        self.calls = 0
        self.callback = lambda: None
        self.sync = install(self.root, self.read, lambda: self.busy)
        frame = self.root.winfo_children()[0]
        self.entry = next(w for w in frame.winfo_children() if isinstance(w, ttk.Entry))
        self.label = next(w for w in frame.winfo_children() if isinstance(w, ttk.Label))
        self.button = next(w for w in frame.winfo_children() if isinstance(w, ttk.Button))
        self.select(AWARD)

    def select(self, value):
        self.entry.delete(0, 'end')
        self.entry.insert(0, value)

    def read(self, **kwargs):
        self.calls += 1
        self.callback()
        return report()

    def assert_cleared_then_fresh(self):
        self.assertEqual(self.label.cget('text'), INITIAL)
        self.callback = lambda: None
        self.button.invoke()
        self.assertIn('Latest batch: 1', self.label.cget('text'))

    def test_selection_round_trip_invalidates_inflight_result(self):
        def change():
            self.select('CONT_AWD_OTHER')
            self.select(AWARD)
        self.callback = change
        self.button.invoke()
        self.assert_cleared_then_fresh()

    def test_observed_halt_resume_invalidates_inflight_result(self):
        def change():
            self.busy = True
            self.assertFalse(self.sync())
            self.busy = False
            self.assertTrue(self.sync())
        self.callback = change
        self.button.invoke()
        self.assert_cleared_then_fresh()

    def test_nested_inspection_does_not_read_or_restore_old_result(self):
        def nested():
            self.callback = lambda: None
            self.button.invoke()
        self.callback = nested
        self.button.invoke()
        self.assertEqual(self.calls, 1)
        self.assert_cleared_then_fresh()

    def test_uninterrupted_inspection_displays_result(self):
        self.button.invoke()
        self.assertEqual(self.calls, 1)
        self.assertIn('Latest batch: 1', self.label.cget('text'))
