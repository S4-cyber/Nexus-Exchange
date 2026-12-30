import unittest
from tk_case import NativeTkCase
from unittest.mock import Mock

from nexus_exchange.retention_panel import RetentionSelection, UNAVAILABLE, APPLY_UNCERTAIN

AWARD = 'CONT_AWD_FIXTURE'
BEFORE = '2026-12-06T00:00:00+00:00'


def plan():
    return dict(format='nexus-history-retention-v1', award_id=AWARD, before=BEFORE,
                state_sha256='a'*64, plan_sha256='b'*64, remove_batch_sha256=['c'*64],
                remove_count=1, retained_scope_count=2,
                external_authority=False, execution_eligible=False)


class RetentionSelectionTests(unittest.TestCase):
    def setUp(self):
        self.preview = Mock(side_effect=lambda **kw: plan())
        self.apply = Mock(return_value=dict(award_id=AWARD, removed_count=1,
                         external_authority=False, execution_eligible=False))
        self.blocked = Mock(return_value=False)
        self.selection = RetentionSelection(self.preview, self.apply, self.blocked)

    def test_preview_then_explicit_confirm_consumes_pin(self):
        self.assertIn('Remove 1', self.selection.preview(AWARD, BEFORE))
        self.preview.assert_called_once_with(award_id=AWARD, before=BEFORE, confirmed=True)
        self.apply.assert_not_called()
        self.assertEqual(self.selection.apply(AWARD, BEFORE, False), UNAVAILABLE)
        self.apply.assert_not_called()
        self.selection.preview(AWARD, BEFORE)
        self.assertIn('Removed 1', self.selection.apply(AWARD, BEFORE, True))
        self.apply.assert_called_once_with(award_id=AWARD, before=BEFORE,
                    expected_plan_sha256='b'*64, confirmed=True)
        self.assertEqual(self.selection.apply(AWARD, BEFORE, True), UNAVAILABLE)
        self.assertEqual(self.apply.call_count, 1)

    def test_edit_and_reset_invalidate(self):
        for award, before in [('CONT_AWD_OTHER', BEFORE), (AWARD, '2026-12-07T00:00:00+00:00')]:
            self.selection.preview(AWARD, BEFORE)
            self.assertEqual(self.selection.apply(award, before, True), UNAVAILABLE)
        self.selection.preview(AWARD, BEFORE)
        self.selection.reset()
        self.assertEqual(self.selection.apply(AWARD, BEFORE, True), UNAVAILABLE)
        self.apply.assert_not_called()

    def test_invalid_scope_and_noncanonical_cutoff(self):
        for award, before in [('../bad', BEFORE), (AWARD, '2026-12-06'),
                              (AWARD, '2026-12-06T00:00:00Z'), (AWARD, 'bad')]:
            self.assertEqual(self.selection.preview(award, before), UNAVAILABLE)
        self.preview.assert_not_called()

    def test_busy_or_halted_discards_pending(self):
        self.selection.preview(AWARD, BEFORE)
        self.blocked.return_value = True
        self.assertEqual(self.selection.apply(AWARD, BEFORE, True), UNAVAILABLE)
        self.blocked.return_value = False
        self.assertEqual(self.selection.apply(AWARD, BEFORE, True), UNAVAILABLE)
        self.apply.assert_not_called()

    def test_malformed_or_noop_preview_does_not_enable_apply(self):
        for field, value in [('award_id', 'CONT_AWD_OTHER'), ('before', 'bad'),
                             ('remove_count', True), ('retained_scope_count', 0),
                             ('plan_sha256', 'bad'), ('external_authority', True)]:
            row = plan()
            row[field] = value
            self.preview.side_effect = None
            self.preview.return_value = row
            self.assertEqual(self.selection.preview(AWARD, BEFORE), UNAVAILABLE)
            self.assertFalse(self.selection.ready)
        row = plan()
        row.update(remove_count=0, remove_batch_sha256=[])
        self.preview.return_value = row
        self.assertIn('No qualifying', self.selection.preview(AWARD, BEFORE))
        self.assertFalse(self.selection.ready)
        self.apply.assert_not_called()

    def test_stale_or_ambiguous_apply_never_retries(self):
        for outcome in [ValueError('private state'), dict(award_id=AWARD, removed_count=2,
                              external_authority=False, execution_eligible=False)]:
            self.selection.preview(AWARD, BEFORE)
            self.apply.side_effect = outcome if isinstance(outcome, Exception) else None
            self.apply.return_value = outcome
            self.assertEqual(self.selection.apply(AWARD, BEFORE, True), APPLY_UNCERTAIN)
            self.assertFalse(self.selection.ready)
        self.assertEqual(self.apply.call_count, 2)

    def test_pin_is_copied_not_mutable_provider_data(self):
        row = plan()
        self.preview.side_effect = None
        self.preview.return_value = row
        self.selection.preview(AWARD, BEFORE)
        row['plan_sha256'] = 'd'*64
        self.selection.apply(AWARD, BEFORE, True)
        self.assertEqual(self.apply.call_args.kwargs['expected_plan_sha256'], 'b'*64)


class RetentionWidgetTests(NativeTkCase):
    def test_explicit_widget_sequence(self):
        import tkinter as tk
        from tkinter import ttk
        from nexus_exchange.retention_panel import install_retention
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk display unavailable')
        self.addCleanup(root.destroy)
        root.withdraw()
        award = tk.StringVar(master=root, value=AWARD)
        preview = Mock(side_effect=lambda **kw: plan())
        apply = Mock(return_value=dict(award_id=AWARD, removed_count=1,
                     external_authority=False, execution_eligible=False))
        clear = Mock()
        install_retention(root, award, preview, apply, lambda: False, clear)
        children = root.winfo_children()
        cutoff = next(w for w in children if isinstance(w, ttk.Entry))
        check = next(w for w in children if isinstance(w, ttk.Checkbutton))
        actions = next(w for w in children if isinstance(w, ttk.Frame))
        preview_button, remove_button = actions.winfo_children()
        cutoff.insert(0, BEFORE)
        self.assertEqual(str(remove_button['state']), 'disabled')
        preview_button.invoke()
        self.assertEqual(str(remove_button['state']), 'disabled')
        check.invoke()
        self.assertEqual(str(remove_button['state']), 'normal')
        award.set('CONT_AWD_OTHER')
        self.assertEqual(str(remove_button['state']), 'disabled')
        award.set(AWARD)
        preview_button.invoke()
        check.invoke()
        remove_button.invoke()
        apply.assert_called_once_with(award_id=AWARD, before=BEFORE,
                    expected_plan_sha256='b'*64, confirmed=True)
        clear.assert_called_once_with()
        self.assertEqual(str(remove_button['state']), 'disabled')
