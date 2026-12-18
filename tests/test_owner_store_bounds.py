"""Corrupt local owner-store rows must not cross the SQLite/Python boundary."""
import sqlite3
from unittest import TestCase

from nexus_exchange import owner_authorization_epoch as epoch, owner_passphrase as phrase

SUBJECT = 'a' * 32


class CaptureRows:
    def __init__(self, db):
        self.db = db
        self.rows = []

    def execute(self, sql, *args):
        result = self.db.execute(sql, *args).fetchall()
        self.rows.append(result)
        return self

    def fetchall(self):
        return self.rows[-1]


class OwnerStoreBoundsTests(TestCase):
    def fixture(self, kind):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        if kind == 'epoch':
            db.execute(epoch._SCHEMA)
            db.execute(epoch._LOGIN_SCHEMA)
            db.execute('INSERT INTO owner_epoch VALUES (1, ?, 2, 1)', (SUBJECT,))
            return db, epoch.OwnerAuthorizationEpoch._read
        db.execute(phrase._SCHEMA)
        db.execute('INSERT INTO owner_passphrase VALUES (1, ?, ?, ?, 0)',
                   (SUBJECT, b's'*32, b'v'*32))
        return db, phrase.OwnerPassphraseStore._read

    def test_normal_rows_and_exact_schema_still_admitted(self):
        db, read = self.fixture('epoch')
        self.assertEqual(read(db, SUBJECT), (2, True))
        db, read = self.fixture('phrase')
        self.assertEqual(read(db, SUBJECT), (b's'*32, b'v'*32, 0))

    def test_epoch_oversized_fields_not_returned(self):
        db, read = self.fixture('epoch')
        db.execute('PRAGMA ignore_check_constraints=ON')
        db.execute('UPDATE owner_epoch SET subject=zeroblob(2000000), '
                   'revision=zeroblob(2000000), enabled=zeroblob(2000000)')
        captured = CaptureRows(db)
        with self.assertRaises(PermissionError):
            read(captured, SUBJECT)
        self.assertTrue(captured.rows[-1] == [(1, None, None, None)])

    def test_passphrase_oversized_counter_not_returned(self):
        db, read = self.fixture('phrase')
        db.execute('PRAGMA ignore_check_constraints=ON')
        db.execute('UPDATE owner_passphrase SET failures=zeroblob(2000000), '
                   'salt=zeroblob(2000000), verifier=zeroblob(2000000)')
        captured = CaptureRows(db)
        with self.assertRaises(PermissionError):
            read(captured, SUBJECT)
        self.assertTrue(captured.rows[-1] == [(1, SUBJECT, None, None, None)])

    def test_oversized_unexpected_schema_sql_not_returned(self):
        for kind in ('epoch', 'phrase'):
            with self.subTest(kind=kind):
                db, read = self.fixture(kind)
                db.execute("CREATE TABLE zz_bounds (x TEXT DEFAULT '" + 'x'*16000 + "')")
                captured = CaptureRows(db)
                with self.assertRaises(PermissionError):
                    read(captured, SUBJECT)
                self.assertTrue(captured.rows[0][-1] == ('table', 'zz_bounds', None))

    def test_legacy_epoch_schema_and_non_ascii_subject(self):
        db, read = self.fixture('epoch')
        db.execute('DROP TABLE owner_login_claim')
        self.assertEqual(epoch.OwnerAuthorizationEpoch._schema_version(db), 1)
        self.assertEqual(read(db, SUBJECT), (2, True))
        for kind in ('epoch', 'phrase'):
            db, read = self.fixture(kind)
            table = 'owner_epoch' if kind == 'epoch' else 'owner_passphrase'
            db.execute('UPDATE ' + table + ' SET subject=?', ('Ω'*32,))
            with self.assertRaises(PermissionError):
                read(db, SUBJECT)
