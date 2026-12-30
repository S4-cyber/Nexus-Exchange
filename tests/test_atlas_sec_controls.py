"""Native SEC control regressions; synthetic consent and dispatcher, no I/O."""
from datetime import datetime, timezone
from types import SimpleNamespace
import tkinter as tk
from tkinter import messagebox, ttk
from tk_case import NativeTkCase
from unittest.mock import patch

from nexus_exchange.atlas_sec_controls import SecEvidenceControls


class SecNativeControlsTests(NativeTkCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Native Tk display unavailable')
        self.addCleanup(self.root.destroy)
        self.window = ttk.Frame(self.root)
        self.window.pack()
        self.status = ttk.Label(self.window)
        self.status.pack()
        self.details = ''
        self.calls = []
        self.cancel_count = 0
        self.busy = False
        self.visible = True
        self.scope = True
        self.approve = False
        self.receipt = SimpleNamespace(claims=(('a' * 64, 'NEXUS-SEC-CIK', 'buyer'),),
            opportunity_key='sample', manifest_sha256='b' * 64, observation_sha256='c' * 64)
        self.result = SimpleNamespace(opportunity_key='sample', manifest_sha256='b' * 64,
            observation_sha256='c' * 64, organization_key='a' * 64, role='buyer',
            source_url='https://data.sec.gov/submissions/CIK0000000123.json', response_sha256='d' * 64,
            retrieved_at=datetime.now(timezone.utc), holds=('SOURCE_ASSERTIONS_ONLY',))
        preparer = patch('nexus_exchange.atlas_sec_controls.prepare_sec_provider_consent',
            side_effect=lambda **kwargs: SimpleNamespace(confirmation_text=lambda:
                'GET https://data.sec.gov/ ' + kwargs['requester_email'], **kwargs))
        preparer.start()
        self.addCleanup(preparer.stop)
        self.controls = SecEvidenceControls(self.window, window=self.window, status=self.status,
            write_details=lambda value: setattr(self, 'details', value),
            blocked=lambda: self.busy or not self.visible, scope_current=lambda _receipt: self.scope,
            select_file=lambda **_kwargs: None, review=lambda *_args, **_kwargs: None,
            dispatch=self.dispatch, provider_current=lambda: self.visible, confirm_provider=self.confirm,
            ask_requester=lambda *_args, **_kwargs: next(self.requesters))
        self.controls.frame.pack()
        self.root.update()
        self.select_claim()

    def select_claim(self):
        self.requesters = iter(('Synthetic company', 'fixture@example.test'))
        self.controls.set_receipt(self.receipt)
        self.controls.selector.current(0)
        self.controls.selector.event_generate('<<ComboboxSelected>>')
        self.root.update()
        self.controls.cik.insert(0, '123')

    def confirm(self, _title, text, **kwargs):
        self.assertEqual(kwargs['default'], messagebox.NO)
        self.assertIn('fixture@example.test', text)
        return self.approve

    def dispatch(self, **kwargs):
        self.calls.append(kwargs)
        self.busy = True
        self.assertTrue(kwargs['owner_current']())
        return self.cancel

    def cancel(self):
        self.cancel_count += 1

    def complete(self):
        self.busy = False
        self.calls[-1]['deliver'](SimpleNamespace(state='COMPLETE', result=self.result))

    def test_decline(self):
        self.controls.provider_button.invoke()
        self.assertFalse(self.calls)
        self.assertEqual(self.controls.cik.get(), '')
        self.assertEqual(self.details, '')

    def test_success_excludes_own_busy_slot_and_requester_data(self):
        self.approve = True
        self.controls.provider_button.invoke()
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(self.calls[0]['owner_current']())
        self.assertTrue(self.controls.provider_button.instate(('disabled',)))
        self.complete()
        self.assertIn('HISTORICAL SEC PROVIDER METADATA', self.details)
        self.assertIn('d' * 64, self.details)
        self.assertNotIn('fixture@example.test', self.details)
        self.assertEqual(self.controls.cik.get(), '')

    def test_hide_cancels_and_suppresses_late_result(self):
        self.approve = True
        self.controls.provider_button.invoke()
        self.window.pack_forget()
        self.root.update()
        self.assertEqual(self.cancel_count, 1)
        self.window.pack()
        self.root.update()
        self.complete()
        self.assertNotIn('HISTORICAL SEC PROVIDER METADATA', self.details)

    def test_destroy_cancels_and_suppresses_late_result(self):
        self.approve = True
        self.controls.provider_button.invoke()
        self.window.destroy()
        self.root.update()
        self.assertEqual(self.cancel_count, 1)
        self.complete()
        self.assertNotIn('HISTORICAL SEC PROVIDER METADATA', self.details)

    def test_scope_change_in_confirmation(self):
        def change(*_args, **_kwargs):
            self.scope = False
            return True
        self.controls.confirm_provider = change
        self.controls.provider_button.invoke()
        self.assertFalse(self.calls)

    def test_scope_change_pending(self):
        self.approve = True
        self.controls.provider_button.invoke()
        self.scope = False
        self.assertFalse(self.calls[-1]['owner_current']())
        self.complete()
        self.assertNotIn('HISTORICAL SEC PROVIDER METADATA', self.details)

    def test_requester_prompt_cancel(self):
        self.requesters = iter((None,))
        self.controls.provider_button.invoke()
        self.assertFalse(self.calls)
        self.assertEqual(self.controls.cik.get(), '')
