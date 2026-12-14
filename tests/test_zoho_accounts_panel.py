import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from nexus_exchange import accounts_panel as panel

RECORD = dict(version=1, region='US', email='owner@example.test',
              client_id='fixture-client', client_secret='fixture-secret',
              refresh_token='fixture-refresh')


class Widget:
    def __init__(self, parent=None, **kwargs):
        self.options = kwargs
    def pack(self, **kwargs):
        pass
    def configure(self, **kwargs):
        self.options.update(kwargs)


class ZohoAccountsTests(unittest.TestCase):
    def setUp(self):
        self.buttons = []
        self.widgets = []
        self.record = None
        self.vault = Mock()
        self.vault.load.side_effect = lambda kind: self.record if kind == 'zoho' else None
        self.blocked = Mock(return_value=False)
        self.submit = Mock(return_value=True)
        self.ask = Mock()
        self.confirm = Mock(return_value=True)
        self.probe = Mock(return_value=SimpleNamespace(count=3))
        def label(parent=None, **kwargs):
            widget = Widget(parent, **kwargs)
            self.widgets.append(widget)
            return widget
        def button(parent=None, **kwargs):
            self.buttons.append(kwargs)
            return Widget(parent, **kwargs)
        mocks = dict(ttk=SimpleNamespace(Label=label, Frame=Widget, Button=button),
                     simpledialog=SimpleNamespace(askstring=self.ask),
                     messagebox=SimpleNamespace(askyesno=self.confirm),
                     AccountVault=Mock(return_value=self.vault),
                     probe_mailbox=self.probe, os=SimpleNamespace(name='nt', environ={}))
        for key, value in mocks.items():
            patcher = patch.object(panel, key, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.refresh = panel.install(None, '.', self.submit, self.blocked, Mock())

    def click(self, label):
        next(b['command'] for b in self.buttons if b['text'] == label)()

    def work(self, stopped=lambda: False):
        args, kwargs = self.submit.call_args
        self.assertEqual(kwargs, {'resume_allowed': False})
        return args[0](stopped)

    def test_save_is_local_and_masks_credentials(self):
        self.ask.side_effect = [RECORD[k] for k in ('email', 'client_id', 'client_secret', 'refresh_token')]
        self.click('Set up Zoho')
        self.assertEqual(self.ask.call_count, 4)
        self.assertTrue(all(c.kwargs.get('show') for c in self.ask.call_args_list[1:]))
        self.work()
        self.vault.save.assert_called_once_with('zoho', RECORD)
        self.probe.assert_not_called()

    def test_cancel_or_invalid_input_never_submits(self):
        self.ask.side_effect = [RECORD['email'], None]
        self.click('Set up Zoho')
        self.submit.assert_not_called()
        self.ask.side_effect = ['invalid', 'client', 'secret', 'refresh']
        self.click('Set up Zoho')
        self.submit.assert_not_called()
        self.vault.save.assert_not_called()

    def test_probe_requires_fresh_consent(self):
        self.record = RECORD.copy()
        self.confirm.return_value = False
        self.click('Test Zoho read')
        self.submit.assert_not_called()
        self.probe.assert_not_called()
        self.assertIn(RECORD['email'], self.confirm.call_args.args[1])
        self.assertNotIn(RECORD['refresh_token'], self.confirm.call_args.args[1])

    def test_probe_status_count_only_and_no_resume(self):
        self.record = RECORD.copy()
        self.click('Test Zoho read')
        message = self.work()
        self.assertIn('3', message)
        self.assertNotIn(RECORD['email'], message)
        args, kwargs = self.probe.call_args
        self.assertIs(args[0], self.vault)
        self.assertEqual(kwargs['expected_email'], RECORD['email'])
        self.assertIs(kwargs['approved'], True)
        self.assertEqual(kwargs['limit'], 10)
        self.assertIs(kwargs['halt_check'](), False)
        self.vault.save.assert_not_called()

    def test_same_mailbox_record_replacement_denies_probe(self):
        self.record = RECORD.copy()
        self.click('Test Zoho read')
        self.record['refresh_token'] = 'different'
        with self.assertRaises(PermissionError):
            self.work()
        self.probe.assert_not_called()

    def test_halt_denies_save_and_probe(self):
        self.ask.side_effect = [RECORD[k] for k in ('email', 'client_id', 'client_secret', 'refresh_token')]
        self.click('Set up Zoho')
        with self.assertRaises(PermissionError):
            self.work(lambda: True)
        self.vault.save.assert_not_called()
        self.record = RECORD.copy()
        self.click('Test Zoho read')
        with self.assertRaises(PermissionError):
            self.work(lambda: True)
        self.probe.assert_not_called()

    def test_busy_missing_record_and_post_dialog_busy(self):
        self.click('Test Zoho read')
        self.submit.assert_not_called()
        self.record = RECORD.copy()
        self.blocked.return_value = True
        self.click('Test Zoho read')
        self.confirm.assert_not_called()
        self.blocked.side_effect = [False, True]
        self.click('Test Zoho read')
        self.submit.assert_not_called()

    def test_status_never_displays_credentials_or_identity(self):
        self.record = RECORD.copy()
        self.refresh()
        rendered = repr([w.options for w in self.widgets])
        self.assertIn('Saved locally', rendered)
        for key in ('email', 'client_id', 'client_secret', 'refresh_token'):
            self.assertNotIn(RECORD[key], rendered)
