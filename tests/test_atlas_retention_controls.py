import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace
from tk_case import NativeTkCase
from unittest.mock import Mock

from nexus_exchange.atlas_retention_controls import RetentionControls


class RetentionControlsTests(NativeTkCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk display unavailable')
        self.addCleanup(self.root.destroy)
        self.root.withdraw()
        self.blocked = False
        self.status = ttk.Label(self.root)
        self.details = ''
        self.picker = Mock(return_value='synthetic.json')
        self.preview = SimpleNamespace(opportunity_key='a'*64, manifest_sha256='b'*64,
            observation_sha256='c'*64, claims=(('d'*64, 'EXAMPLE', 'buyer'),))
        self.review = Mock(return_value=(self.preview,))
        self.retain = Mock(return_value=object())
        self.confirm = Mock(return_value=True)
        self.panel = RetentionControls(self.root, window=self.root, status=self.status,
            write_details=lambda value: setattr(self, 'details', value), clear_workspace=self.clear,
            blocked=lambda: self.blocked, select_file=self.picker, preview=self.review,
            retain=self.retain, render_receipt=lambda _: 'Historical unverified receipt', confirm=self.confirm)

    def clear(self):
        self.panel.clear()
        self.details = ''

    def select(self):
        self.panel.load()
        self.panel.selector.current(0)
        self.panel.show_selection()

    def test_withdrawn_display_cannot_authorize_highlighted_row(self):
        self.select()
        def withdraw(*args, **kwargs):
            self.panel.displayed = None
            self.details = ""
            return True
        self.confirm.side_effect = withdraw
        self.panel.save()
        self.confirm.assert_called_once()
        self.retain.assert_not_called()
        self.assertIn("No receipt retained", self.status["text"])

    def test_preview_requires_explicit_selection_and_confirmation(self):
        self.panel.load()
        self.assertTrue(self.panel.save_button.instate(('disabled',)))
        self.panel.save()
        self.confirm.assert_not_called()
        self.panel.selector.current(0)
        self.panel.show_selection()
        self.assertIn(self.preview.observation_sha256, self.details)
        self.assertIn(self.preview.claims[0][0], self.details)
        self.assertNotIn('synthetic.json', self.details)
        self.panel.save()
        self.assertEqual(self.confirm.call_args.kwargs['default'], 'no')
        self.assertIs(self.retain.call_args.kwargs['preview'], self.preview)
        self.assertTrue(self.retain.call_args.kwargs['approved'])
        self.assertFalse(self.panel.selector.get())
        self.assertTrue(self.panel.save_button.instate(('disabled',)))
        self.assertIn('Historical unverified receipt', self.details)

    def test_decline_invalidates_preview(self):
        self.select()
        self.confirm.return_value = False
        self.panel.save()
        self.retain.assert_not_called()
        self.assertTrue(self.panel.save_button.instate(('disabled',)))
        self.assertEqual(self.details, '')

    def test_halt_or_selection_change_during_confirmation_denies(self):
        self.select()
        def halt(*args, **kwargs):
            self.blocked = True
            return True
        self.confirm.side_effect = halt
        self.panel.save()
        self.retain.assert_not_called()
        self.blocked = False
        self.select()
        def change(*args, **kwargs):
            self.panel.show_selection()
            return True
        self.confirm.side_effect = change
        self.panel.save()
        self.retain.assert_not_called()
        self.assertEqual(self.details, '')

    def test_clear_and_cancel_file_never_reuse_old_preview(self):
        self.select()
        self.picker.return_value = ''
        self.panel.load()
        self.panel.save()
        self.retain.assert_not_called()
        self.assertFalse(self.panel.selector.get())
        self.assertEqual(self.details, '')

    def test_rejected_write_clears_preview(self):
        self.select()
        self.retain.side_effect = ValueError('source drift')
        self.panel.save()
        self.assertIn('rejected', self.status.cget('text'))
        self.assertEqual(self.details, '')
        self.assertTrue(self.panel.save_button.instate(('disabled',)))

    def test_invalidated_during_picker_never_reads_file(self):
        def cancel(*args, **kwargs):
            self.panel.invalidate()
            return 'synthetic.json'
        self.picker.side_effect = cancel
        self.panel.load()
        self.review.assert_not_called()
        self.assertFalse(self.panel.selector.get())
