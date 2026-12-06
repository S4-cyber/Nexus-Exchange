"""Owned synthetic transport fixtures; never contact SAM or use real keys."""
from datetime import datetime, timezone, timedelta
import json
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from nexus_exchange.sam_registration_fetch import fetch_registration, RegistrationFetchError

UEI = 'ABC123DEF456'
KEY = 'synthetic_fixture_key'
NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)


def body(**updates):
    row = dict(ueiSAM=UEI, samRegistered='Yes', registrationStatus='Active',
               publicDisplayFlag='Y', exclusionStatusFlag='N', ueiStatus='Active',
               purposeOfRegistrationCode='Z2', registrationExpirationDate='2027-01-01',
               activationDate='2026-01-01')
    row.update(updates)
    return json.dumps(dict(totalRecords=1, entityData=[dict(entityRegistration=row)])).encode()


class FetchTests(unittest.TestCase):
    def fixture(self, raw=None, status=200, content_type='application/json', encoding=None):
        conn = Mock()
        res = conn.getresponse.return_value
        res.status = status
        res.getheader.side_effect = lambda name: {'Content-Type': content_type,
                                                 'Content-Encoding': encoding}.get(name)
        res.read.return_value = body() if raw is None else raw
        return conn, res

    def call(self, **overrides):
        args = dict(approved=True, public_key_confirmed=True, quota_confirmed=True,
                    halt_check=lambda: False, clock=lambda: NOW)
        args.update(overrides)
        return fetch_registration(UEI, KEY, **args)

    @patch('nexus_exchange.sam_registration_fetch.http.client.HTTPSConnection')
    def test_exact_fixed_request_and_redacted_result(self, connect):
        conn, res = self.fixture()
        connect.return_value = conn
        result = self.call()
        connect.assert_called_once()
        self.assertEqual(connect.call_args.args, ('api.sam.gov', 443))
        self.assertEqual(connect.call_args.kwargs['timeout'], 10)
        self.assertTrue(connect.call_args.kwargs['context'].check_hostname)
        method, target = conn.request.call_args.args
        parsed = urlsplit(target)
        self.assertEqual((method, parsed.path, parsed.netloc), ('GET', '/entity-information/v3/entities', ''))
        self.assertEqual(parse_qs(parsed.query), dict(ueiSAM=[UEI], api_key=[KEY],
                         samRegistered=['Yes'], includeSections=['entityRegistration']))
        self.assertEqual(conn.request.call_count, 1)
        res.read.assert_called_once_with(131073)
        conn.close.assert_called_once()
        self.assertEqual(result['status'], 'REPORTED_ACTIVE_ALL_AWARDS')
        self.assertEqual(result['requests'], 1)
        self.assertFalse(result['issuer_authenticated'])
        self.assertFalse(result['external_authority'])
        self.assertNotIn(UEI, repr(result))
        self.assertNotIn(KEY, repr(result))

    @patch('nexus_exchange.sam_registration_fetch.http.client.HTTPSConnection')
    def test_separate_explicit_consent_and_unknown_halt(self, connect):
        for change in ({'approved': 1}, {'public_key_confirmed': False}, {'quota_confirmed': None},
                       {'halt_check': lambda: None}, {'halt_check': None}):
            with self.subTest(change=change), self.assertRaises(PermissionError):
                self.call(**change)
        connect.assert_not_called()

    @patch('nexus_exchange.sam_registration_fetch.http.client.HTTPSConnection')
    def test_halt_before_dispatch(self, connect):
        with self.assertRaises(PermissionError):
            self.call(halt_check=Mock(side_effect=[False, True]))
        connect.return_value.request.assert_not_called()

    @patch('nexus_exchange.sam_registration_fetch.http.client.HTTPSConnection')
    def test_halt_after_response_no_body_read(self, connect):
        conn, res = self.fixture()
        connect.return_value = conn
        with self.assertRaises(PermissionError):
            self.call(halt_check=Mock(side_effect=[False, False, True]))
        res.read.assert_not_called()
        conn.close.assert_called_once()

    @patch('nexus_exchange.sam_registration_fetch.http.client.HTTPSConnection')
    def test_no_redirect_retry_or_error_body(self, connect):
        for status in (301, 302, 401, 403, 404, 429, 500, 503):
            with self.subTest(status=status):
                conn, res = self.fixture(status=status)
                connect.return_value = conn
                with self.assertRaises(RegistrationFetchError) as caught:
                    self.call()
                self.assertNotIn(KEY, str(caught.exception))
                conn.request.assert_called_once()
                res.read.assert_not_called()
                conn.close.assert_called_once()

    @patch('nexus_exchange.sam_registration_fetch.http.client.HTTPSConnection')
    def test_response_size_type_encoding_and_nonpublic(self, connect):
        for kwargs in ({'raw': b'x'*131073}, {'raw': body(publicDisplayFlag='N')},
                       {'raw': body(ueiSAM='ABC123DEF457')}, {'raw': body(legalBusinessName=KEY)},
                       {'encoding': 'gzip'}, {'content_type': 'text/html'}):
            with self.subTest(kwargs=tuple(kwargs)):
                conn, res = self.fixture(**kwargs)
                connect.return_value = conn
                with self.assertRaises(RegistrationFetchError):
                    self.call()
                conn.close.assert_called_once()

    @patch('nexus_exchange.sam_registration_fetch.http.client.HTTPSConnection')
    def test_transport_error_redacted_and_close(self, connect):
        conn, res = self.fixture()
        conn.request.side_effect = OSError(KEY)
        connect.return_value = conn
        with self.assertRaises(RegistrationFetchError) as caught:
            self.call()
        self.assertNotIn(KEY, str(caught.exception))
        self.assertTrue(caught.exception.__suppress_context__)
        conn.close.assert_called_once()

    @patch('nexus_exchange.sam_registration_fetch.http.client.HTTPSConnection')
    def test_invalid_clock_or_backward_and_elapsed_limit(self, connect):
        with self.assertRaises(ValueError):
            self.call(clock=lambda: NOW.replace(tzinfo=None))
        connect.assert_not_called()
        for end in (NOW-timedelta(seconds=1), NOW+timedelta(seconds=31)):
            conn, res = self.fixture()
            connect.return_value = conn
            with self.assertRaises(RegistrationFetchError):
                self.call(clock=Mock(side_effect=[NOW,end]))
            conn.close.assert_called_once()

    @patch('nexus_exchange.sam_registration_fetch.http.client.HTTPSConnection')
    def test_invalid_identity_key_never_connect(self, connect):
        for uei, key in ((UEI+'~', KEY), (UEI, 'bad&key'), (UEI, UEI)):
            with self.assertRaises(ValueError):
                fetch_registration(uei, key, approved=True, public_key_confirmed=True,
                    quota_confirmed=True, halt_check=lambda: False)
        connect.assert_not_called()


if __name__ == '__main__':
    unittest.main()
