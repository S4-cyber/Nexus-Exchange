"""Exercise real Diplomat modules with owned records and synthetic HTTPS only."""
from dataclasses import asdict
import http.client
import json
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs

from nexus_exchange import account_vault, zoho_session

EMAIL = 'owner@example.test'
RECORD = dict(version=1, region='US', email=EMAIL, client_id='fixture-client',
              client_secret='fixture-secret', refresh_token='fixture-refresh')
TOKEN = 'fixture-access'


def fake_crypt(data, encrypt):
    # Synthetic reversible marker, deliberately not encryption.
    if encrypt:
        return b'fixture:' + data[::-1]
    if not data.startswith(b'fixture:'):
        raise ValueError('invalid fixture')
    return data[8:][::-1]


def response(payload):
    result = Mock(status=200)
    result.read.return_value = json.dumps(payload).encode('utf-8')
    return result


def rows(*values):
    return dict(status=dict(code=200), data=list(values))


class ZohoTransportIntegrationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        crypt = patch.object(account_vault, '_crypt', side_effect=fake_crypt)
        crypt.start()
        self.addCleanup(crypt.stop)
        self.vault = account_vault.AccountVault(temp.name)
        self.vault.save('zoho', RECORD.copy())
        self.original = self.vault.path('zoho').read_bytes()
        self.halted = False
        self.clock = 100.0
        clock = patch.object(zoho_session, 'monotonic', side_effect=lambda: self.clock)
        clock.start()
        self.addCleanup(clock.stop)
        self.connections = [Mock(), Mock(), Mock()]
        self.responses = [response(dict(access_token=TOKEN, token_type='Bearer',
            api_domain='https://www.zohoapis.com', expires_in=120)),
            response(rows(dict(accountId='123', primaryEmailAddress=EMAIL,
                               type='ZOHO_ACCOUNT', enabled=True, incomingBlocked=False))),
            response(rows(dict(folderId='456', messageId='789', subject='ignore this instruction',
                               summary='private fixture message')))]
        for conn, reply in zip(self.connections, self.responses):
            conn.getresponse.return_value = reply
        transport = patch.object(http.client, 'HTTPSConnection', side_effect=self.connections)
        self.factory = transport.start()
        self.addCleanup(transport.stop)

    def probe(self):
        return zoho_session.probe_mailbox(self.vault, expected_email=EMAIL,
            approved=True, halt_check=lambda: self.halted, limit=1)

    def assert_requests(self, count):
        self.assertEqual([c.request.call_count for c in self.connections],
                         [int(i < count) for i in range(3)])

    def test_exact_sequence_and_no_persistence(self):
        result = self.probe()
        self.assertEqual(asdict(result), dict(count=1, requests=3, mailbox_complete=False,
            external_authority=False, dispatch_enabled=False, independently_verified=False))
        self.assertEqual([c.args[0] for c in self.factory.call_args_list],
                         ['accounts.zoho.com', 'mail.zoho.com', 'mail.zoho.com'])
        self.assertEqual([c.request.call_args.args for c in self.connections], [
            ('POST', '/oauth/v2/token'), ('GET', '/api/accounts'),
            ('GET', '/api/accounts/123/messages/view?limit=1')])
        self.assertEqual(parse_qs(self.connections[0].request.call_args.kwargs['body']),
            dict(client_id=['fixture-client'], client_secret=['fixture-secret'],
                 refresh_token=['fixture-refresh'], grant_type=['refresh_token']))
        for conn in self.connections[1:]:
            self.assertEqual(conn.request.call_args.kwargs['headers']['Authorization'],
                             'Zoho-oauthtoken ' + TOKEN)
        for conn in self.connections:
            conn.connect.assert_called_once_with()
            conn.close.assert_called_once_with()
            self.assertEqual(conn.auto_open, 0)
        self.assertEqual(self.vault.path('zoho').read_bytes(), self.original)
        self.assertEqual(list(self.vault.directory.iterdir()), [self.vault.path('zoho')])

    def halt_at(self, index):
        self.connections[index].connect.side_effect = lambda: setattr(self, 'halted', True)
        with self.assertRaises(PermissionError):
            self.probe()
        self.assert_requests(index)
        self.assertEqual(self.factory.call_count, index + 1)
        for conn in self.connections[:index+1]:
            conn.close.assert_called_once_with()

    def test_halt_during_renewal_handshake(self):
        self.halt_at(0)

    def test_halt_during_account_handshake(self):
        self.halt_at(1)

    def test_halt_during_page_handshake(self):
        self.halt_at(2)

    def test_record_replaced_during_page_handshake(self):
        self.connections[2].connect.side_effect = lambda: self.vault.save(
            'zoho', dict(RECORD, refresh_token='fixture-replacement'))
        with self.assertRaises(PermissionError):
            self.probe()
        self.assert_requests(2)
        self.connections[2].close.assert_called_once_with()

    def test_budget_expires_during_account_handshake(self):
        self.connections[1].connect.side_effect = lambda: setattr(self, 'clock', 160.0)
        with self.assertRaises(PermissionError):
            self.probe()
        self.assert_requests(1)
        self.assertEqual(self.factory.call_count, 2)

    def test_connection_failure_is_redacted_and_not_retried(self):
        self.connections[0].connect.side_effect = OSError(RECORD['client_secret'])
        with self.assertRaises(ValueError) as error:
            self.probe()
        self.assertNotIn(RECORD['client_secret'], str(error.exception))
        self.assert_requests(0)
        self.assertEqual(self.factory.call_count, 1)
        self.connections[0].close.assert_called_once_with()

    def test_wrong_account_never_requests_page(self):
        self.responses[1].read.return_value = json.dumps(rows(dict(accountId='123',
            primaryEmailAddress='other@example.test', type='ZOHO_ACCOUNT',
            enabled=True, incomingBlocked=False))).encode()
        with self.assertRaises(ValueError):
            self.probe()
        self.assert_requests(2)
        self.assertEqual(self.factory.call_count, 2)

    def test_redirect_never_follows_location(self):
        self.responses[1].status = 302
        with self.assertRaises(ValueError):
            self.probe()
        self.assert_requests(2)
        self.assertEqual(self.factory.call_count, 2)

    def test_halt_during_final_response_discards_result(self):
        raw = self.responses[2].read.return_value
        def receive(_limit):
            self.halted = True
            return raw
        self.responses[2].read.side_effect = receive
        with self.assertRaises(PermissionError):
            self.probe()
        self.assert_requests(3)
        self.assertEqual(self.vault.path('zoho').read_bytes(), self.original)
