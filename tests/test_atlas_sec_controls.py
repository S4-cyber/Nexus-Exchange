import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace
from datetime import datetime, timezone
import unittest
from unittest.mock import Mock

from nexus_exchange.atlas_sec_controls import SecEvidenceControls


class SecEvidenceControlsTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk display unavailable')
        self.addCleanup(self.root.destroy)
        self.root.withdraw()
        self.status = ttk.Label(self.root)
        self.details = ''
        self.blocked = False
        self.scope = True
        self.claim = ('d'*64, 'NEXUS-SEC-CIK', 'supplier')
        self.receipt = SimpleNamespace(opportunity_key='a'*64, manifest_sha256='b'*64,
            observation_sha256='c'*64, claims=(self.claim, ('e'*64, 'OTHER', 'buyer')))
        self.result = SimpleNamespace(opportunity_key='a'*64, manifest_sha256='b'*64,
            observation_sha256='c'*64, organization_key='d'*64, role='supplier',
            source_url='https://data.sec.gov/submissions/CIK0000000123.json',
            response_sha256='f'*64, evaluated_at=datetime(2026, 11, 30, tzinfo=timezone.utc),
            holds=('LOCAL_RESPONSE_ORIGIN_UNAUTHENTICATED',))
        self.picker = Mock(return_value='synthetic.json')
        self.confirm = Mock(return_value=True)
        self.review = Mock(return_value=self.result)
        self.panel = SecEvidenceControls(self.root, window=self.root, status=self.status,
            write_details=lambda value: setattr(self, 'details', value), blocked=lambda: self.blocked,
            scope_current=lambda receipt: self.scope and receipt is self.receipt,
            select_file=self.picker, review=self.review, confirm=self.confirm)

    def select(self):
        self.panel.set_receipt(self.receipt)
        self.panel.selector.current(0)
        self.panel.show_selection()
        self.panel.cik.insert(0, '123')

    def test_exact_selection_confirmation_and_minimal_report(self):
        self.panel.set_receipt(self.receipt)
        self.assertEqual(len(self.panel.selector.cget('values')), 1)
        self.panel.run()
        self.picker.assert_not_called()
        self.select()
        self.assertIn(self.claim[0], self.details)
        self.panel.run()
        self.assertEqual(self.confirm.call_args.kwargs['default'], 'no')
        self.assertIs(self.review.call_args.kwargs['selected_receipt'], self.receipt)
        self.assertEqual(self.review.call_args.kwargs['organization_key'], self.claim[0])
        self.assertEqual(self.review.call_args.kwargs['declared_cik'], '123')
        self.assertIs(self.review.call_args.kwargs['approved'], True)
        self.assertIn('LOCAL_RESPONSE_ORIGIN_UNAUTHENTICATED', self.details)
        self.assertIn('NO INDEPENDENT VERIFICATION OR AUTHORITY', self.details)
        self.assertIn('Expected endpoint (not retrieved)', self.details)
        self.assertNotIn('synthetic.json', self.details)
        self.assertEqual(self.panel.cik.get(), '')
        self.assertTrue(self.panel.review_button.instate(('disabled',)))
        self.panel.invalidate()
        self.assertEqual(self.details, '')

    def test_cancel_or_denial_never_reads(self):
        self.select()
        self.confirm.return_value = False
        self.panel.run()
        self.review.assert_not_called()
        self.assertEqual(self.details, '')
        self.select()
        self.picker.return_value = ''
        self.panel.run()
        self.review.assert_not_called()
        self.assertTrue(self.panel.review_button.instate(('disabled',)))

    def test_scope_halt_and_cik_drift_during_modal(self):
        for drift in ('scope', 'halt', 'cik'):
            with self.subTest(drift=drift):
                self.scope, self.blocked = True, False
                self.select()
                def change(*args, **kwargs):
                    if drift == 'scope':
                        self.scope = False
                    elif drift == 'halt':
                        self.blocked = True
                    else:
                        self.panel.cik.delete(0, 'end')
                    return True
                self.confirm.side_effect = change
                self.panel.run()
                self.review.assert_not_called()
                self.assertEqual(self.details, '')

    def test_invalidation_during_picker_and_backend(self):
        self.select()
        def cancel(*args, **kwargs):
            self.panel.invalidate()
            return 'synthetic.json'
        self.picker.side_effect = cancel
        self.panel.run()
        self.review.assert_not_called()
        self.select()
        self.picker.side_effect = None
        def drift(*args, **kwargs):
            self.scope = False
            self.assertTrue(kwargs['halt_check']())
            return self.result
        self.review.side_effect = drift
        self.panel.run()
        self.assertEqual(self.details, '')

    def test_rejected_backend_and_no_supported_claims(self):
        self.select()
        self.review.side_effect = ValueError('sensitive source path')
        self.panel.run()
        self.assertIn('rejected', self.status.cget('text'))
        self.assertEqual(self.details, '')
        self.assertEqual(self.panel.cik.get(), '')
        self.receipt.claims = (('e'*64, 'OTHER', 'buyer'),)
        self.panel.set_receipt(self.receipt)
        self.assertFalse(self.panel.selector.cget('values'))
        self.assertTrue(self.panel.review_button.instate(('disabled',)))
