"""Owned synthetic credentials only; never contact a provider."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from nexus_exchange import account_vault as v


def fixture():
    return dict(version=1, region='US', email='owner@example.test',
                client_id='fixture-client', client_secret='fixture-secret',
                refresh_token='fixture-refresh')


class ZohoVaultTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.vault = v.AccountVault(self.root)
        self.path = self.root / 'account-zoho.dpapi'

    def test_missing_and_fixed_path(self):
        self.assertEqual(self.vault.path('zoho'), self.path)
        self.assertIsNone(self.vault.load('zoho'))

    def test_save_only_protected_output_and_round_trip(self):
        value = fixture()
        encrypted = b'opaque-fixture-ciphertext'
        plain = json.dumps(dict(kind='zoho', value=value)).encode()
        with patch.object(v, '_crypt', side_effect=[encrypted, plain]) as crypt:
            self.vault.save('zoho', value)
            self.assertEqual(self.path.read_bytes(), encrypted)
            self.assertEqual(json.loads(crypt.call_args.args[0]), dict(kind='zoho', value=value))
            self.assertEqual(self.vault.load('zoho'), value)
            crypt.assert_called_with(encrypted, False)
        self.vault.forget('zoho')
        self.assertFalse(self.path.exists())

    def test_invalid_schema_does_not_encrypt_or_replace(self):
        self.path.write_bytes(b'old-protected')
        cases = [dict(fixture(), version=True), dict(fixture(), version=2),
                 dict(fixture(), region='EU'), dict(fixture(), access_token='fixture-access'),
                 dict(fixture(), host='example.test'), dict(fixture(), send=True),
                 dict(fixture(), scope='mail.ALL'), {k: x for k, x in fixture().items() if k != 'refresh_token'}]
        with patch.object(v, '_crypt') as crypt:
            for value in cases:
                with self.subTest(keys=list(value)), self.assertRaises(ValueError):
                    self.vault.save('zoho', value)
            crypt.assert_not_called()
        self.assertEqual(self.path.read_bytes(), b'old-protected')

    def test_invalid_fields_fail_without_secret_echo(self):
        with patch.object(v, '_crypt') as crypt:
            for field in ('client_id', 'client_secret', 'refresh_token'):
                for bad in ('', 'fixture-secret\r\nheader', 'x'*4097, None, True, 'https://example.test'):
                    with self.subTest(field=field), self.assertRaises(ValueError) as err:
                        self.vault.save('zoho', dict(fixture(), **{field: bad}))
                    self.assertNotIn('fixture-secret', str(err.exception))
            for email in ('', 'owner@example.test\n', 'owner@localhost', 'x'*255+'@example.test', None):
                with self.assertRaises(ValueError):
                    self.vault.save('zoho', dict(fixture(), email=email))
            crypt.assert_not_called()

    def test_decrypted_record_revalidated(self):
        self.path.write_bytes(b'opaque-fixture')
        for value in (dict(fixture(), region='EU'), dict(fixture(), send=True),
                      dict(fixture(), refresh_token='fixture-secret\n'), {}):
            plain = json.dumps(dict(kind='zoho', value=value)).encode()
            with patch.object(v, '_crypt', return_value=plain), self.assertRaises(ValueError) as err:
                self.vault.load('zoho')
            self.assertNotIn('fixture-secret', str(err.exception))

    def test_wrong_kind_rejected(self):
        self.path.write_bytes(b'opaque-fixture')
        plain = json.dumps(dict(kind='sam', value=fixture())).encode()
        with patch.object(v, '_crypt', return_value=plain), self.assertRaises(ValueError):
            self.vault.load('zoho')

    @unittest.skipIf(os.name == 'nt', 'non-Windows fail-closed check')
    def test_no_plaintext_fallback(self):
        with self.assertRaises(OSError):
            self.vault.save('zoho', fixture())
        self.assertFalse(self.path.exists())

    @unittest.skipUnless(os.name == 'nt', 'actual Windows DPAPI required')
    def test_real_windows_dpapi_round_trip(self):
        value = fixture()
        self.vault.save('zoho', value)
        raw = self.path.read_bytes()
        self.assertNotIn(value['refresh_token'].encode(), raw)
        self.assertNotIn(value['client_secret'].encode(), raw)
        self.assertEqual(self.vault.load('zoho'), value)
        self.vault.forget('zoho')
        self.assertIsNone(self.vault.load('zoho'))
