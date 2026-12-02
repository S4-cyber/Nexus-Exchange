import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from nexus_exchange.organization_memory_write import open_existing_archive, revoke_exact

KEY = 'a' * 64
MANIFEST = 'b' * 64
OTHER = 'c' * 64


class OrganizationMemoryWriteTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name).resolve() / 'archive.sqlite3'
        self.db = sqlite3.connect(self.path, isolation_level=None)
        self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE observations_v1 (payload TEXT)')
        self.db.execute("INSERT INTO observations_v1 VALUES ('preserve')")

    def seed(self):
        self.db.execute('CREATE TABLE organization_claims_v1 (opportunity_key TEXT, manifest_sha256 TEXT, claims_json TEXT)')
        self.db.executemany('INSERT INTO organization_claims_v1 VALUES (?,?,?)',
                            [(KEY, MANIFEST, 'corrupt'), (KEY, OTHER, 'untouched')])

    def revoke(self, db=None, check=lambda: None):
        return revoke_exact(self.db if db is None else db, KEY, MANIFEST, check_active=check)

    def test_existing_only_and_no_schema_creation(self):
        missing = self.path.with_name('missing.sqlite3')
        with self.assertRaises(ValueError):
            with open_existing_archive(missing):
                pass
        self.assertFalse(missing.exists())
        with open_existing_archive(self.path) as db:
            self.assertEqual(self.revoke(db), 0)
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='organization_claims_v1'").fetchone())
        unrelated = self.path.with_name('unrelated.sqlite3')
        sqlite3.connect(unrelated).close()
        with self.assertRaises(ValueError):
            with open_existing_archive(unrelated):
                pass

    def test_exact_revocation_reopen_and_idempotence(self):
        self.seed()
        with open_existing_archive(self.path) as db:
            self.assertEqual(self.revoke(db), 1)
            self.assertEqual(self.revoke(db), 0)
        self.assertEqual(self.db.execute('SELECT * FROM organization_claims_v1').fetchall(), [(KEY, OTHER, 'untouched')])
        self.assertEqual(self.db.execute('SELECT * FROM observations_v1').fetchall(), [('preserve',)])

    def test_trigger_and_duplicate_scope_rejected(self):
        self.seed()
        self.db.execute('CREATE TEMP TRIGGER block BEFORE DELETE ON main.organization_claims_v1 BEGIN SELECT RAISE(IGNORE); END')
        with self.assertRaises(ValueError):
            self.revoke()
        self.db.execute('DROP TRIGGER temp.block')
        self.db.execute('INSERT INTO organization_claims_v1 VALUES (?,?,?)', (KEY, MANIFEST, 'duplicate'))
        with self.assertRaises(ValueError):
            self.revoke()
        self.assertEqual(self.db.execute('SELECT count(*) FROM organization_claims_v1').fetchone(), (3,))

    def test_halt_before_commit_rolls_back_and_outer_transaction_preserved(self):
        self.seed()
        def check():
            if self.db.execute('SELECT count(*) FROM organization_claims_v1').fetchone() == (1,):
                raise PermissionError('halted')
        with self.assertRaises(PermissionError):
            self.revoke(check=check)
        self.assertEqual(self.db.execute('SELECT count(*) FROM organization_claims_v1').fetchone(), (2,))
        self.assertFalse(self.db.in_transaction)
        self.db.execute('BEGIN')
        self.db.execute("INSERT INTO observations_v1 VALUES ('caller pending')")
        with self.assertRaisesRegex(sqlite3.OperationalError, 'ORGANIZATION_WRITE_REQUIRES_OWN_TRANSACTION'):
            self.revoke()
        self.assertTrue(self.db.in_transaction)
        self.assertEqual(self.db.execute('SELECT count(*) FROM organization_claims_v1').fetchone(), (2,))
        self.assertEqual(self.db.execute('SELECT count(*) FROM observations_v1').fetchone(), (2,))
        with closing(sqlite3.connect(self.path)) as observer:
            self.assertEqual(observer.execute('SELECT count(*) FROM observations_v1').fetchone(), (1,))
        self.db.execute('ROLLBACK')
        self.assertEqual(self.db.execute('SELECT count(*) FROM observations_v1').fetchone(), (1,))

    def test_main_scope_ignores_temp_shadow_and_invalid_digest(self):
        self.seed()
        self.db.execute('CREATE TEMP TABLE organization_claims_v1 AS SELECT * FROM main.organization_claims_v1')
        with self.assertRaises(ValueError):
            revoke_exact(self.db, 'bad', MANIFEST, check_active=lambda: None)
        self.assertEqual(self.revoke(), 1)
        self.assertEqual(self.db.execute('SELECT count(*) FROM temp.organization_claims_v1').fetchone(), (2,))
