import unittest
from unittest.mock import Mock, patch
from dataclasses import asdict

from nexus_exchange import zoho_session as z
from nexus_exchange.zoho_refresh import AccessGrant
from nexus_exchange.zoho_read import MailPage

EMAIL = 'owner@example.test'
RECORD = dict(version=1, region='US', email=EMAIL, client_id='fixture-client',
              client_secret='fixture-secret', refresh_token='fixture-refresh')


class ZohoSessionTests(unittest.TestCase):
    def setUp(self):
        self.record = RECORD.copy()
        self.vault = Mock()
        self.vault.load.side_effect = lambda kind: self.record
        self.time = 100.0
        for name, value in [('monotonic', lambda: self.time),
                            ('renew_access', self.renew), ('read_page', self.read)]:
            p = patch.object(z, name, side_effect=value)
            setattr(self, name + '_mock', p.start())
            self.addCleanup(p.stop)

    def renew(self, **kwargs):
        self.assertIs(kwargs['approved'], True)
        if kwargs['halt_check']():
            raise PermissionError('halted')
        return AccessGrant('fixture-access', 120)

    def read(self, email, token, **kwargs):
        self.assertEqual((email, token), (EMAIL, 'fixture-access'))
        self.assertIs(kwargs['approved'], True)
        if kwargs['halt_check']():
            raise PermissionError('halted')
        return MailPage('123', (('456', '789'),), 1)

    def probe(self, **changes):
        args = dict(expected_email=EMAIL, approved=True, halt_check=lambda: False, limit=1)
        args.update(changes)
        return z.probe_mailbox(self.vault, **args)

    def test_one_renewal_one_page_only_count_exposed(self):
        result = self.probe()
        self.renew_access_mock.assert_called_once()
        self.read_page_mock.assert_called_once()
        self.assertEqual(asdict(result), dict(count=1, requests=3, mailbox_complete=False,
                                            external_authority=False, dispatch_enabled=False,
                                            independently_verified=False))
        self.vault.save.assert_not_called()
        self.vault.forget.assert_not_called()
        self.assertNotIn(EMAIL, repr(result))

    def test_no_consent_or_unknown_halt_before_vault(self):
        for change in ({'approved': 1}, {'approved': None}, {'halt_check': lambda: None},
                       {'halt_check': lambda: 0}, {'halt_check': lambda: True}):
            with self.subTest(change=change), self.assertRaises(PermissionError):
                self.probe(**change)
        self.vault.load.assert_not_called()
        self.renew_access_mock.assert_not_called()

    def test_invalid_limit_before_vault(self):
        for limit in (True, 0, 26, '1'):
            with self.assertRaises(ValueError):
                self.probe(limit=limit)
        self.vault.load.assert_not_called()

    def test_missing_invalid_or_wrong_selected_record(self):
        for record in (None, {}, dict(RECORD, email='other@example.test'),
                       dict(RECORD, region='EU'), dict(RECORD, access_token='fixture-access')):
            self.record = record
            with self.subTest(record=record), self.assertRaises(ValueError):
                self.probe()
        self.renew_access_mock.assert_not_called()

    def test_vault_error_redacted(self):
        self.vault.load.side_effect = OSError('fixture-secret')
        with self.assertRaises(ValueError) as error:
            self.probe()
        self.assertNotIn('fixture-secret', str(error.exception))
        self.renew_access_mock.assert_not_called()

    def test_record_change_during_renewal_denies_read(self):
        def changed(**kwargs):
            grant = self.renew(**kwargs)
            self.record['refresh_token'] = 'replacement'
            return grant
        self.renew_access_mock.side_effect = changed
        with self.assertRaises(PermissionError):
            self.probe()
        self.read_page_mock.assert_not_called()

    def test_removal_during_page_denies_result(self):
        def removed(*args, **kwargs):
            page = self.read(*args, **kwargs)
            self.record = None
            return page
        self.read_page_mock.side_effect = removed
        with self.assertRaises(PermissionError):
            self.probe()

    def test_expired_grant_denies_read(self):
        def expired(**kwargs):
            self.time += 3
            return AccessGrant('fixture-access', 2)
        self.renew_access_mock.side_effect = expired
        with self.assertRaises(PermissionError):
            self.probe()
        self.read_page_mock.assert_not_called()

    def test_clock_regression_during_page_denies_result(self):
        def regressed(*args, **kwargs):
            page = self.read(*args, **kwargs)
            self.time -= 1
            return page
        self.read_page_mock.side_effect = regressed
        with self.assertRaises(PermissionError):
            self.probe()

    def test_budget_exhausted_during_renewal(self):
        def slow(**kwargs):
            self.time += 60
            return AccessGrant('fixture-access', 120)
        self.renew_access_mock.side_effect = slow
        with self.assertRaises(PermissionError):
            self.probe()
        self.read_page_mock.assert_not_called()

    def test_transport_failure_redacted_and_no_retry(self):
        self.renew_access_mock.side_effect = ValueError('fixture-refresh')
        with self.assertRaises(ValueError) as error:
            self.probe()
        self.assertNotIn('fixture-refresh', str(error.exception))
        self.renew_access_mock.assert_called_once()
        self.read_page_mock.assert_not_called()

    def test_bad_page_count_rejected(self):
        self.read_page_mock.side_effect = None
        self.read_page_mock.return_value = MailPage('123', (), 1)
        with self.assertRaises(ValueError):
            self.probe()

    def test_halt_after_vault_read_prevents_renewal(self):
        with self.assertRaises(PermissionError):
            self.probe(halt_check=lambda: self.vault.load.call_count > 0)
        self.renew_access_mock.assert_not_called()
