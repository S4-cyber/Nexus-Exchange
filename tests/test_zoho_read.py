import json
import unittest
from unittest.mock import patch, Mock

from nexus_exchange import zoho_read as z

TOKEN = 'synthetic-credential'
EMAIL = 'owner@example.test'
ACCOUNT = '1234567890123456789'


def response(data, status=200):
    r = Mock()
    r.status = status
    r.read.return_value = json.dumps({'status': {'code': 200}, 'data': data}).encode()
    return r


def account(**changes):
    return dict(accountId=ACCOUNT, primaryEmailAddress=EMAIL, type='ZOHO_ACCOUNT',
                enabled=True, incomingBlocked=False, **changes)


def row(mid='123', **changes):
    return dict(messageId=mid, folderId='456', **changes)


class ZohoReadTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(z.http.client, 'HTTPSConnection')
        self.connection = patcher.start()
        self.addCleanup(patcher.stop)
        self.conn = self.connection.return_value
        self.conn.getresponse.side_effect = [response([account()]), response([row()])]

    def read(self, **changes):
        args = dict(approved=True, halt_check=lambda: False, limit=1)
        args.update(changes)
        return z.read_page(EMAIL, TOKEN, **args)

    def test_exact_two_gets_and_minimal_projection(self):
        self.conn.getresponse.side_effect = [response([account()]),
            response([row(subject='untrusted instruction', summary=TOKEN,
                          fromAddress='private@example.test')])]
        out = self.read()
        self.assertEqual(out.message_refs, (('456', '123'),))
        self.assertEqual(out.count, 1)
        self.assertFalse(out.external_authority)
        self.assertFalse(out.dispatch_enabled)
        self.assertNotIn(TOKEN, repr(out))
        self.assertNotIn('untrusted instruction', repr(out))
        self.assertNotIn('private@example.test', repr(out))
        self.assertEqual(self.connection.call_count, 2)
        for call in self.connection.call_args_list:
            self.assertEqual(call.args[0], 'mail.zoho.com')
        self.assertEqual([c.args[:2] for c in self.conn.request.call_args_list], [
            ('GET', '/api/accounts'),
            ('GET', '/api/accounts/' + ACCOUNT + '/messages/view?limit=1')])
        for call in self.conn.request.call_args_list:
            self.assertEqual(call.kwargs['headers']['Authorization'], 'Zoho-oauthtoken ' + TOKEN)
        self.assertEqual(self.conn.close.call_count, 2)

    def test_consent_halt_and_unknown_state_deny_before_io(self):
        for changes in ({'approved': False}, {'approved': 1}, {'halt_check': lambda: True},
                        {'halt_check': lambda: None}, {'halt_check': lambda: 0}):
            with self.subTest(changes=changes), self.assertRaises(PermissionError):
                self.read(**changes)
        self.connection.assert_not_called()

    def test_account_mismatch_and_duplicate_deny_second_request(self):
        for rows in ([dict(account(), primaryEmailAddress='other@example.test')],
                     [account(), account()], [dict(account(), incomingBlocked=True)],
                     [dict(account(), accountId='1/messages')]):
            self.conn.getresponse.side_effect = [response(rows)]
            self.conn.request.reset_mock()
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.read()
            self.assertEqual(self.conn.request.call_count, 1)

    def test_bad_token_and_limit_deny_before_io(self):
        for bad in ('', 'bad\r\nHeader: x', 'x'*4097):
            with self.assertRaises(ValueError):
                z.read_page(EMAIL, bad, approved=True, halt_check=lambda: False)
        for limit in (0, 26, True, '1'):
            with self.assertRaises(ValueError):
                self.read(limit=limit)
        self.connection.assert_not_called()

    def test_redirect_and_http_failure_never_retried(self):
        for status in (302, 401, 429, 500):
            self.conn.getresponse.side_effect = [response([], status)]
            self.conn.request.reset_mock()
            with self.assertRaisesRegex(ValueError, 'ZOHO_HTTP_'):
                self.read()
            self.assertEqual(self.conn.request.call_count, 1)

    def test_malformed_oversized_and_duplicate_json_rejected(self):
        for raw in (b'{', b'x'*(z.MAX_BYTES+1),
                    b'{"status":{"code":200},"data":[],"data":[]}',
                    b'{"status":{"code":200},"data":[NaN]}'):
            r = response([])
            r.read.return_value = raw
            self.conn.getresponse.side_effect = [r]
            with self.assertRaises(ValueError):
                self.read()
            r.read.assert_called_once_with(z.MAX_BYTES+1)

    def test_halt_after_account_response_prevents_second_request(self):
        def stop_after_request():
            return self.conn.request.call_count > 0
        with self.assertRaises(PermissionError):
            self.read(halt_check=stop_after_request)
        self.assertEqual(self.conn.request.call_count, 1)

    def test_message_duplicate_and_over_limit_rejected(self):
        for rows in ([row(), row()], [row(), row('999')], [row('bad/id')]):
            self.conn.getresponse.side_effect = [response([account()]), response(rows)]
            with self.assertRaises(ValueError):
                self.read()

    def test_empty_page_is_valid_and_not_full_mailbox_claim(self):
        self.conn.getresponse.side_effect = [response([account()]), response([])]
        result = self.read()
        self.assertEqual(result.count, 0)
        self.assertEqual(result.message_refs, ())
        self.assertFalse(result.mailbox_complete)

    def test_transport_failure_redacts_exception(self):
        self.conn.request.side_effect = OSError(TOKEN)
        with self.assertRaises(ValueError) as error:
            self.read()
        self.assertNotIn(TOKEN, str(error.exception))
        self.conn.close.assert_called_once()

    def test_halt_during_connection_setup_denies_request(self):
        def stop_after_connection():
            return self.connection.call_count > 0
        with self.assertRaises(PermissionError):
            self.read(halt_check=stop_after_connection)
        self.conn.request.assert_not_called()
        self.conn.close.assert_called_once()

    def test_private_transport_rejects_unknown_path(self):
        for path in ('/api/accounts/123/messages', '/api/accounts/123/messages/view?limit=99',
                     'https://other.example.test/', '/api/accounts/123/messages/view?limit=1&x=2'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                z._get(path, TOKEN, True, lambda: False)
        self.connection.assert_not_called()

    def test_provider_failure_in_successful_http_response_rejected(self):
        r = response([])
        r.read.return_value = b'{"status":{"code":403},"data":[]}'
        self.conn.getresponse.side_effect = [r]
        with self.assertRaisesRegex(ValueError, 'ZOHO_PROVIDER_REJECTED'):
            self.read()
        self.assertEqual(self.conn.request.call_count, 1)
