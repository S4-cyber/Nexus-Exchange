import json
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs

from nexus_exchange import zoho_refresh as z


class RefreshTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(z.http.client, 'HTTPSConnection')
        self.connect = patcher.start()
        self.addCleanup(patcher.stop)
        self.conn = self.connect.return_value
        self.response = Mock(status=200)
        self.conn.getresponse.return_value = self.response
        self.payload = dict(access_token='synthetic-access', token_type='Bearer',
                            api_domain='https://www.zohoapis.com', expires_in=3600)
        self.response.read.side_effect = lambda n: json.dumps(self.payload).encode()

    def renew(self, **changes):
        args = dict(client_id='fixture-client', client_secret='fixture-secret',
                    refresh_token='fixture-refresh', approved=True, halt_check=lambda: False)
        args.update(changes)
        return z.renew_access(**args)

    def test_single_form_post_and_ephemeral_result(self):
        grant = self.renew()
        self.connect.assert_called_once_with('accounts.zoho.com', timeout=12)
        call = self.conn.request.call_args
        self.assertEqual(call.args, ('POST', '/oauth/v2/token'))
        self.assertEqual(parse_qs(call.kwargs['body']), dict(client_id=['fixture-client'],
            client_secret=['fixture-secret'], refresh_token=['fixture-refresh'], grant_type=['refresh_token']))
        self.assertEqual(call.kwargs['headers']['Content-Type'], 'application/x-www-form-urlencoded')
        self.assertEqual(grant.access_token, 'synthetic-access')
        self.assertEqual(grant.expires_in, 3600)
        self.assertNotIn('synthetic-access', repr(grant))
        self.assertFalse(grant.external_authority)
        self.conn.close.assert_called_once()

    def test_invalid_consent_or_halt_blocks_before_io(self):
        for changes in (dict(approved=1), dict(approved=False), dict(halt_check=None),
                        dict(halt_check=lambda: 0), dict(halt_check=lambda: True)):
            with self.subTest(changes=changes), self.assertRaises(PermissionError):
                self.renew(**changes)
        self.connect.assert_not_called()

    def test_invalid_credentials_block_before_io(self):
        for changes in (dict(client_id=''), dict(client_secret='bad\r\nsecret'),
                        dict(refresh_token='a'*4097), dict(refresh_token=True)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.renew(**changes)
        self.connect.assert_not_called()

    def test_halt_during_connection_setup(self):
        with self.assertRaises(PermissionError):
            self.renew(halt_check=lambda: self.connect.call_count > 0)
        self.conn.request.assert_not_called()
        self.conn.close.assert_called_once()

    def test_halt_after_request_discards_token(self):
        with self.assertRaises(PermissionError):
            self.renew(halt_check=lambda: self.conn.request.call_count > 0)
        self.conn.request.assert_called_once()
        self.conn.close.assert_called_once()

    def test_http_errors_no_redirect_or_retry(self):
        for status in (302, 400, 401, 429, 500, True):
            self.response.status = status
            self.conn.request.reset_mock()
            with self.subTest(status=status), self.assertRaises(ValueError):
                self.renew()
            self.conn.request.assert_called_once()
            self.response.read.assert_not_called()

    def test_invalid_grants(self):
        valid = self.payload.copy()
        for change in (dict(expires_in=True), dict(expires_in=0), dict(expires_in=3601),
                       dict(token_type='Basic'), dict(api_domain='https://example.test'),
                       dict(access_token='bad\nvalue'), dict(error='fixture-secret'),
                       dict(refresh_token='unexpected-rotation')):
            self.payload = dict(valid, **change)
            with self.subTest(change=change), self.assertRaises(ValueError) as err:
                self.renew()
            self.assertNotIn('fixture-secret', str(err.exception))

    def test_bad_json_and_response_bound(self):
        self.response.read.side_effect = None
        for raw in (b'{}', b'{', b'{"x":NaN}', b'{"x":1,"x":2}', b'x'*(z.MAX_BYTES+1)):
            self.response.read.return_value = raw
            self.response.read.reset_mock()
            with self.subTest(length=len(raw)), self.assertRaises(ValueError):
                self.renew()
            self.response.read.assert_called_once_with(z.MAX_BYTES+1)

    def test_transport_error_is_redacted(self):
        self.conn.request.side_effect = OSError('fixture-secret')
        with self.assertRaises(ValueError) as err:
            self.renew()
        self.assertNotIn('fixture-secret', str(err.exception))
        self.conn.close.assert_called_once()


if __name__ == '__main__':
    unittest.main()
