import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from nexus_exchange.owner_atomic_enrollment import (
    _initialize_disabled_rows, _verify_disabled_enrollment,
)


class DisabledRecoveryTests(TestCase):
    subject = 'a' * 32
    salt = bytes(32)
    verifier = bytes(range(32))

    def test_only_exact_disabled_commit_is_confirmed_on_fresh_read_connection(self):
        with TemporaryDirectory() as root:
            path = Path(root) / 'candidate.sqlite3'
            writer = sqlite3.connect(path, isolation_level=None)
            try:
                _initialize_disabled_rows(writer, self.subject, self.salt, self.verifier)
            finally:
                writer.close()
            before = path.read_bytes()
            reader = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, isolation_level=None)
            try:
                self.assertIsNone(_verify_disabled_enrollment(reader, self.subject, self.salt, self.verifier))
                self.assertFalse(reader.in_transaction)
                self.assertEqual(reader.execute('PRAGMA query_only').fetchone(), (1,))
                with self.assertRaises(sqlite3.Error):
                    reader.execute('DELETE FROM owner_epoch')
            finally:
                reader.close()
            self.assertEqual(path.read_bytes(), before)

    def test_mismatched_or_noninitial_state_is_never_confirmed(self):
        changes = (
            ('UPDATE owner_epoch SET enabled=1', ()),
            ('UPDATE owner_epoch SET revision=2', ()),
            ('UPDATE owner_passphrase SET failures=1', ()),
            ('UPDATE owner_passphrase SET verifier=?', (b'x' * 32,)),
            ('UPDATE owner_passphrase SET salt=?', (b'x' * 32,)),
            ('UPDATE owner_passphrase SET subject=?', ('b' * 32,)),
            ('INSERT INTO owner_login_claim VALUES (?)', ('c' * 64,)),
            ('DROP TABLE owner_passphrase', ()),
            ('CREATE TABLE extra (value INTEGER)', ()),
            ('PRAGMA user_version=1', ()),
        )
        with TemporaryDirectory() as root:
            for index, (sql, params) in enumerate(changes):
                with self.subTest(sql=sql):
                    path = Path(root) / f'{index}.sqlite3'
                    db = sqlite3.connect(path, isolation_level=None)
                    try:
                        _initialize_disabled_rows(db, self.subject, self.salt, self.verifier)
                        db.execute(sql, params)
                        before = path.read_bytes()
                        with self.assertRaises(PermissionError):
                            _verify_disabled_enrollment(db, self.subject, self.salt, self.verifier)
                        self.assertFalse(db.in_transaction)
                        self.assertEqual(path.read_bytes(), before)
                    finally:
                        db.close()

    def test_empty_database_and_caller_transaction_are_not_recovery(self):
        with TemporaryDirectory() as root:
            db = sqlite3.connect(Path(root) / 'empty.sqlite3', isolation_level=None)
            try:
                with self.assertRaises(PermissionError):
                    _verify_disabled_enrollment(db, self.subject, self.salt, self.verifier)
                self.assertFalse(db.in_transaction)
                self.assertEqual(db.execute('SELECT name FROM main.sqlite_master').fetchall(), [])
                db.execute('BEGIN')
                with self.assertRaises(PermissionError):
                    _verify_disabled_enrollment(db, self.subject, self.salt, self.verifier)
                self.assertTrue(db.in_transaction)
                db.execute('ROLLBACK')
            finally:
                db.close()
