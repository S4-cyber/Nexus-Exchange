"""Owner stores must verify connection safeguards before beginning a transaction."""
import sqlite3
from unittest import TestCase

from nexus_exchange.owner_authorization_epoch import _configure_owner_connection

DENIED = 'synthetic owner denial'


class FilteredConnection:
    """Owned SQLite fixture with one omitted or unsupported PRAGMA."""
    def __init__(self, db, *, ignore=None, unsupported=None):
        self.db = db
        self.ignore = ignore
        self.unsupported = unsupported

    def execute(self, sql):
        if sql == self.ignore:
            return self.db.execute('SELECT 1 WHERE 0')
        if sql == self.unsupported:
            return self.db.execute('SELECT 1 WHERE 0')
        return self.db.execute(sql)


class OwnerConnectionPolicyTests(TestCase):
    def fixture(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        return db

    def configure(self, db, *, write=True):
        _configure_owner_connection(db, write=write, denied=DENIED)

    def test_read_and_write_connection_settings(self):
        for write in (True, False):
            with self.subTest(write=write):
                db = self.fixture()
                self.configure(db, write=write)
                self.assertEqual(db.execute('PRAGMA trusted_schema').fetchone(), (0,))
                self.assertEqual(db.execute('PRAGMA synchronous').fetchone(), (2,))
                self.assertEqual(db.execute('PRAGMA query_only').fetchone(), (int(not write),))
                self.assertFalse(db.in_transaction)

    def test_ignored_trusted_schema_denies(self):
        db = self.fixture()
        db.execute('PRAGMA trusted_schema=ON')
        for write in (True, False):
            with self.subTest(write=write), self.assertRaisesRegex(PermissionError, DENIED):
                self.configure(FilteredConnection(db, ignore='PRAGMA trusted_schema=OFF'), write=write)

    def test_missing_trusted_schema_support_denies(self):
        db = self.fixture()
        with self.assertRaisesRegex(PermissionError, DENIED):
            self.configure(FilteredConnection(db, unsupported='PRAGMA trusted_schema'))

    def test_ignored_synchronous_denies(self):
        db = self.fixture()
        db.execute('PRAGMA synchronous=OFF')
        with self.assertRaisesRegex(PermissionError, DENIED):
            self.configure(FilteredConnection(db, ignore='PRAGMA synchronous=FULL'))

    def test_ignored_read_only_denies(self):
        db = self.fixture()
        with self.assertRaisesRegex(PermissionError, DENIED):
            self.configure(FilteredConnection(db, ignore='PRAGMA query_only=ON'), write=False)

    def test_unexpected_write_query_only_denies(self):
        db = self.fixture()
        db.execute('PRAGMA query_only=ON')
        with self.assertRaisesRegex(PermissionError, DENIED):
            self.configure(db)
