"""Exercise panel admission transitions without live sources or external actions."""
from datetime import timedelta
import os
import tempfile
import unittest
from tk_case import NativeTkCase
from unittest.mock import Mock

import tkinter as tk
from tkinter import ttk

from nexus_exchange.history_panel import INITIAL, UNAVAILABLE, inspect_text, install

AWARD = 'CONT_AWD_FIXTURE'
BEFORE = '2026-12-06T00:00:00+00:00'


def report():
    return dict(award_id=AWARD, observations=[], transactions=[],
                snapshot_verified=False, external_authority=False, execution_eligible=False)


def plan():
    return dict(format='nexus-history-retention-v1', award_id=AWARD, before=BEFORE,
                state_sha256='a'*64, plan_sha256='b'*64, remove_batch_sha256=['c'*64],
                remove_count=1, retained_scope_count=1,
                external_authority=False, execution_eligible=False)


class HistoryAdmissionTests(unittest.TestCase):
    def test_read_result_discarded_after_admission_changes(self):
        for changed in (True, None, 0):
            busy = Mock(side_effect=[False, changed])
            read = Mock(return_value=report())
            self.assertEqual(inspect_text(read, busy, AWARD), UNAVAILABLE)
            read.assert_called_once_with(award_id=AWARD, confirmed=True)

    def test_read_result_discarded_on_failed_recheck(self):
        busy = Mock(side_effect=[False, OSError('private state')])
        self.assertEqual(inspect_text(lambda **kw: report(), busy, AWARD), UNAVAILABLE)


class HistoryPanelWidgetTests(NativeTkCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk display unavailable')
        self.addCleanup(self.root.destroy)
        self.root.withdraw()

    def panel(self, read, blocked, preview, apply, award=AWARD, before=BEFORE):
        sync = install(self.root, read, blocked, preview_retention=preview, apply_retention=apply)
        frame = self.root.winfo_children()[0]
        widgets = frame.winfo_children()
        entries = [w for w in widgets if isinstance(w, ttk.Entry)]
        label = next(w for w in widgets if isinstance(w, ttk.Label))
        inspect = next(w for w in widgets if isinstance(w, ttk.Button))
        check = next(w for w in widgets if isinstance(w, ttk.Checkbutton))
        actions = next(w for w in widgets if isinstance(w, ttk.Frame))
        preview_button, remove = actions.winfo_children()
        entries[0].insert(0, award)
        entries[1].insert(0, before)
        return sync, label, inspect, check, preview_button, remove

    def test_blocked_transition_discards_summary_and_confirmation(self):
        read = Mock(return_value=report())
        preview = Mock(return_value=plan())
        apply = Mock()
        blocked = Mock(return_value=False)
        sync, label, inspect, check, preview_button, remove = self.panel(read, blocked, preview, apply)
        inspect.invoke()
        self.assertIn('No retained observations', label['text'])
        preview_button.invoke()
        check.invoke()
        self.assertEqual(str(remove['state']), 'normal')
        blocked.return_value = True
        sync()
        self.assertEqual(label['text'], UNAVAILABLE)
        for button in (inspect, check, preview_button, remove):
            self.assertEqual(str(button['state']), 'disabled')
            button.invoke()
        blocked.return_value = False
        sync()
        self.assertEqual(label['text'], INITIAL)
        self.assertEqual(str(inspect['state']), 'normal')
        self.assertEqual(str(preview_button['state']), 'normal')
        self.assertEqual(str(remove['state']), 'disabled')
        remove.invoke()
        read.assert_called_once()
        preview.assert_called_once()
        apply.assert_not_called()
        preview_button.invoke()
        self.assertEqual(str(remove['state']), 'disabled')

    def test_unknown_or_failed_admission_disables_controls(self):
        blocked = Mock(return_value=None)
        read, preview, apply = Mock(), Mock(), Mock()
        sync, label, inspect, check, preview_button, remove = self.panel(read, blocked, preview, apply)
        for value in (None, 0, True):
            blocked.return_value = value
            sync()
            self.assertEqual(label['text'], UNAVAILABLE)
            self.assertEqual(str(inspect['state']), 'disabled')
        blocked.side_effect = OSError('private state')
        sync()
        self.assertEqual(str(preview_button['state']), 'disabled')
        inspect.invoke()
        preview_button.invoke()
        read.assert_not_called()
        preview.assert_not_called()
        apply.assert_not_called()

    @unittest.skipUnless(os.name == 'nt', 'native current-user DPAPI requires Windows')
    def test_native_widget_runtime_retention_after_halt(self):
        from nexus_exchange.runtime_guard import RuntimeGuard
        from test_usaspending_history import AWARD as NATIVE_AWARD, NOW, page
        later = NOW + timedelta(seconds=1)
        with tempfile.TemporaryDirectory() as directory:
            with RuntimeGuard(directory, clock=lambda: later) as guard:
                guard.resume()
                for amount, stamp in ((1, NOW), (2, later)):
                    guard.record_transaction_history([page(amount)], award_id=NATIVE_AWARD,
                                                     retrieved_at=stamp, confirmed=True)
                sync, label, inspect, check, preview_button, remove = self.panel(
                    guard.read_transaction_history, guard.is_set,
                    guard.preview_transaction_retention, guard.apply_transaction_retention,
                    NATIVE_AWARD, later.isoformat())
                inspect.invoke()
                self.assertIn('2 retained batches', label['text'])
                preview_button.invoke()
                check.invoke()
                self.assertEqual(str(remove['state']), 'normal')
                guard.set()
                sync()
                guard.resume()
                sync()
                remove.invoke()
                self.assertEqual(len(guard.read_transaction_history(award_id=NATIVE_AWARD,
                                      confirmed=True)['observations']), 2)
                preview_button.invoke()
                check.invoke()
                remove.invoke()
                inspect.invoke()
                self.assertIn('1 retained batches', label['text'])
            with RuntimeGuard(directory, clock=lambda: later) as guard:
                guard.resume()
                result = guard.read_transaction_history(award_id=NATIVE_AWARD, confirmed=True)
                self.assertEqual([x['obligation_cents'] for x in result['transactions']], [200])
                self.assertFalse(result['execution_eligible'])
