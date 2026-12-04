from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from nexus_exchange import account_vault, diplomat_archive as archive

NOW = datetime(2026, 12, 3, tzinfo=timezone.utc)
DRAFT = 'a' * 64
RECIPIENT = 'b' * 64
BODY = 'Local synthetic draft only.'


def fixture_crypt(data, encrypt):
    if encrypt:
        return b'fixture:' + data[::-1]
    if not data.startswith(b'fixture:'):
        raise ValueError('bad fixture')
    return data[8:][::-1]


class DraftArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = archive.DraftArchive(self.root)
        self.halted = False
        self.crypt = patch.object(account_vault, '_crypt', side_effect=fixture_crypt).start()
        self.addCleanup(patch.stopall)

    def args(self, **changes):
        return dict(dict(now=NOW, approved=True, halt_check=lambda: self.halted), **changes)

    def save(self, **changes):
        self.store.save(DRAFT, RECIPIENT, BODY, **self.args(**changes))

    def recall(self, **changes):
        return self.store.recall(DRAFT, RECIPIENT, **self.args(**changes))

    def test_roundtrip_and_exact_scope(self):
        self.assertIsNone(self.recall())
        self.save()
        result = self.recall()
        self.assertEqual(result.body, BODY)
        self.assertNotIn(BODY, repr(result))
        self.assertFalse(result.external_authority)
        self.assertFalse(result.delivery_verified)
        self.assertIsNone(self.store.recall(DRAFT, 'c'*64, **self.args()))
        self.assertNotIn(BODY.encode(), self.store.path.read_bytes())
        self.assertEqual(list(self.root.iterdir()), [self.store.path])

    def test_no_consent_or_halt_no_access(self):
        for options in ({'approved': False}, {'approved': 1}, {'halt_check': lambda: None},
                        {'halt_check': lambda: True}):
            with self.assertRaises(PermissionError):
                self.save(**options)
            with self.assertRaises(PermissionError):
                self.recall(**options)
        self.crypt.assert_not_called()
        self.assertFalse(self.store.path.exists())

    def test_expiry_future_and_explicit_prune(self):
        self.save()
        self.assertIsNone(self.recall(now=NOW+archive.RETENTION))
        with self.assertRaises(ValueError):
            self.recall(now=NOW-timedelta(seconds=1))
        self.assertEqual(self.store.prune(**self.args(now=NOW+archive.RETENTION)), 1)
        self.assertIsNone(self.recall(now=NOW+archive.RETENTION))

    def test_forget_is_scoped(self):
        self.save()
        self.store.save('c'*64, RECIPIENT, 'Second draft', **self.args())
        self.assertTrue(self.store.forget(DRAFT, RECIPIENT, **self.args()))
        self.assertFalse(self.store.forget(DRAFT, RECIPIENT, **self.args()))
        self.assertIsNone(self.recall())
        self.assertEqual(self.store.recall('c'*64, RECIPIENT, **self.args()).body, 'Second draft')

    def test_duplicate_and_capacity_do_not_overwrite(self):
        self.save()
        before = self.store.path.read_bytes()
        with self.assertRaises(ValueError):
            self.save()
        self.assertEqual(self.store.path.read_bytes(), before)
        for i in range(1, archive.MAX_DRAFTS):
            self.store.save(f'{i:064x}', RECIPIENT, BODY, **self.args())
        before = self.store.path.read_bytes()
        with self.assertRaises(ValueError):
            self.store.save('f'*64, RECIPIENT, BODY, **self.args())
        self.assertEqual(self.store.path.read_bytes(), before)

    def test_invalid_scope_body_clock(self):
        for draft, recipient, body in (('../x', RECIPIENT, BODY), (DRAFT, 'B'*64, BODY),
                                       (DRAFT, RECIPIENT, ''), (DRAFT, RECIPIENT, 'x'*4097),
                                       (DRAFT, RECIPIENT, 'x\x00y')):
            with self.assertRaises(ValueError):
                self.store.save(draft, recipient, body, **self.args())
        with self.assertRaises(ValueError):
            self.save(now=NOW.replace(tzinfo=None))
        self.assertFalse(self.store.path.exists())

    def test_malformed_envelope_fails_closed(self):
        raw = json.dumps(dict(kind=archive.KIND, value={'items': [], 'external_authority': True})).encode()
        self.store.path.write_bytes(fixture_crypt(raw, True))
        before = self.store.path.read_bytes()
        with self.assertRaises(ValueError):
            self.recall()
        with self.assertRaises(ValueError):
            self.save()
        self.assertEqual(self.store.path.read_bytes(), before)

    def test_halt_during_encryption_preserves_previous_record(self):
        self.save()
        before = self.store.path.read_bytes()
        def stop(data, encrypt):
            if encrypt:
                self.halted = True
            return fixture_crypt(data, encrypt)
        self.crypt.side_effect = stop
        with self.assertRaises(PermissionError):
            self.store.save('c'*64, RECIPIENT, BODY, **self.args())
        self.assertEqual(self.store.path.read_bytes(), before)
        self.assertEqual(list(self.root.iterdir()), [self.store.path])

    def test_encryption_failure_no_plaintext_fallback(self):
        self.crypt.side_effect = OSError('fixture failure')
        with self.assertRaises(OSError):
            self.save()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_corrupt_record_and_symlink_rejected(self):
        self.store.path.write_bytes(b'corrupt')
        with self.assertRaises(ValueError):
            self.recall()
        self.store.path.unlink()
        target = self.root / 'target'
        target.write_bytes(b'untouched')
        try:
            self.store.path.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest('symlinks unavailable')
        with self.assertRaises(ValueError):
            self.save()
        self.assertEqual(target.read_bytes(), b'untouched')


@unittest.skipUnless(os.name == 'nt', 'requires actual Windows DPAPI')
class WindowsDraftArchiveTest(unittest.TestCase):
    def test_real_dpapi_roundtrip(self):
        with TemporaryDirectory() as directory:
            store = archive.DraftArchive(directory)
            args = dict(now=NOW, approved=True, halt_check=lambda: False)
            store.save(DRAFT, RECIPIENT, BODY, **args)
            self.assertNotIn(BODY.encode(), store.path.read_bytes())
            self.assertEqual(store.recall(DRAFT, RECIPIENT, **args).body, BODY)
            self.assertTrue(store.forget(DRAFT, RECIPIENT, **args))
            self.assertIsNone(store.recall(DRAFT, RECIPIENT, **args))
