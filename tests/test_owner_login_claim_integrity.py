"""Owned synthetic SQLite fixtures; no live identity or credentials."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from nexus_exchange.owner_authorization_epoch import OwnerAuthorizationEpoch, _login_digest


class OwnerLoginClaimIntegrityTests(unittest.TestCase):
    subject = '1' * 32
    login = '2' * 32
    other = '3' * 32

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'auth.sqlite3'
        self.epoch = OwnerAuthorizationEpoch(self.path)
        self.epoch.initialize(self.subject)
        self.epoch.change(self.subject, expected=1, enabled=True)
        self.epoch.claim_login(self.subject, expected=2, login=self.login)
        self.digest = _login_digest(self.subject, 2, self.login)

    def write(self, sql, params=()):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(sql, params)

    def rows(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            return db.execute('SELECT typeof(digest), hex(digest) FROM owner_login_claim ORDER BY digest').fetchall()

    def test_binary_alias_cannot_reopen_consumed_login(self):
        for encoding in ('ascii', 'utf-16-le', 'utf-16-be'):
            with self.subTest(encoding=encoding):
                self.write('DELETE FROM owner_login_claim')
                self.write('INSERT INTO owner_login_claim VALUES (?)', (self.digest.encode(encoding),))
                before = self.rows()
                with self.assertRaises(PermissionError):
                    self.epoch.claim_login(self.subject, expected=2, login=self.login)
                self.assertEqual(self.rows(), before)

    def test_malformed_records_deny_new_and_existing_review(self):
        for malformed in (b'bad', 'a' * 63, 'G' * 64, 'a' * 64 + '\0tail', 12, 'é' * 64):
            with self.subTest(malformed=malformed):
                self.write('DELETE FROM owner_login_claim WHERE digest != ?', (self.digest,))
                self.write('INSERT INTO owner_login_claim VALUES (?)', (malformed,))
                before = self.rows()
                with self.assertRaises(PermissionError):
                    self.epoch.login_is_claimed(self.subject, expected=2, login=self.login)
                with self.assertRaises(PermissionError):
                    self.epoch.claim_login(self.subject, expected=2, login=self.other)
                self.assertEqual(self.rows(), before)

    def test_capacity_checks_do_not_hide_invalid_history(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany('INSERT INTO owner_login_claim VALUES (?)',
                           ((f'{n:064x}',) for n in range(1023)))
        self.assertTrue(self.epoch.login_is_claimed(self.subject, expected=2, login=self.login))
        with self.assertRaises(PermissionError):
            self.epoch.claim_login(self.subject, expected=2, login=self.other)
        self.write('INSERT INTO owner_login_claim VALUES (?)', ('f' * 64,))
        with self.assertRaises(PermissionError):
            self.epoch.login_is_claimed(self.subject, expected=2, login=self.login)

    def test_corrupt_history_does_not_prevent_revocation(self):
        self.write('INSERT INTO owner_login_claim VALUES (?)', (b'bad',))
        self.assertEqual(self.epoch.change(self.subject, expected=2, enabled=False), 3)
        self.assertEqual(self.epoch.current(self.subject), (3, False))
        self.assertEqual(self.rows(), [])

    def test_valid_history_preserves_login_semantics(self):
        self.assertTrue(self.epoch.login_is_claimed(self.subject, expected=2, login=self.login))
        self.assertFalse(self.epoch.login_is_claimed(self.subject, expected=2, login=self.other))
        self.epoch.claim_login(self.subject, expected=2, login=self.other)
        self.assertTrue(self.epoch.login_is_claimed(self.subject, expected=2, login=self.other))
        with self.assertRaises(PermissionError):
            self.epoch.claim_login(self.subject, expected=2, login=self.login)


if __name__ == '__main__':
    unittest.main()
