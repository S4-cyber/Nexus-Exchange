"""Native Atlas deletion boundary against a real, synthetic SQLite archive."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from nexus_exchange.atlas_memory_revoke import revoke_selected_receipt

KEY = 'a' * 64
MANIFEST = 'b' * 64
OTHER = 'c' * 64


class AtlasMemoryRevokeTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name).resolve() / 'archive.sqlite3'
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('CREATE TABLE observations_v1 (payload TEXT)')
            db.execute("INSERT INTO observations_v1 VALUES ('preserve')")
            db.execute('CREATE TABLE organization_claims_v1 (opportunity_key TEXT, manifest_sha256 TEXT, claims_json TEXT)')
            db.executemany('INSERT INTO organization_claims_v1 VALUES (?, ?, ?)',
                [(KEY, MANIFEST, 'corrupt'), (KEY, OTHER, 'preserve'), (OTHER, MANIFEST, 'preserve')])

    def revoke(self, **overrides):
        inputs = dict(compiled_archive_path=self.path, opportunity_key=KEY,
            manifest_sha256=MANIFEST, approved=True, halt_check=lambda: False)
        inputs.update(overrides)
        return revoke_selected_receipt(**inputs)

    def read(self):
        with closing(sqlite3.connect(self.path)) as db:
            return (db.execute('SELECT * FROM organization_claims_v1 ORDER BY opportunity_key, manifest_sha256').fetchall(),
                    db.execute('SELECT * FROM observations_v1').fetchall())

    def test_exact_removal_and_idempotence(self):
        self.assertEqual(self.revoke(), 1)
        self.assertEqual(self.revoke(), 0)
        self.assertEqual(self.read(), ([(KEY, OTHER, 'preserve'), (OTHER, MANIFEST, 'preserve')], [('preserve',)]))

    def test_denied_or_unknown_state_never_opens(self):
        original = self.read()
        with patch('nexus_exchange.atlas_memory_revoke.open_existing_archive') as opener:
            for approved, halted in ((False, False), (1, False), (None, False), (True, True), (True, None)):
                with self.subTest(approved=approved, halted=halted), self.assertRaises(PermissionError):
                    self.revoke(approved=approved, halt_check=lambda: halted)
            with self.assertRaises(ValueError):
                self.revoke(manifest_sha256='bad')
            with self.assertRaises(ValueError):
                self.revoke(compiled_archive_path=None)
            opener.assert_not_called()
        self.assertEqual(self.read(), original)

    def test_dynamic_halt_every_checkpoint_rolls_back(self):
        original = self.read()
        for boundary in range(1, 6):
            state = iter([False] * (boundary - 1) + [True])
            with self.subTest(boundary=boundary), self.assertRaises(PermissionError):
                self.revoke(halt_check=lambda: next(state))
            self.assertEqual(self.read(), original)

    def test_missing_or_unrelated_archive_never_created_or_modified(self):
        missing = self.path.with_name('missing.sqlite3')
        with self.assertRaises(ValueError):
            self.revoke(compiled_archive_path=missing)
        self.assertFalse(missing.exists())
        unrelated = self.path.with_name('unrelated.sqlite3')
        with closing(sqlite3.connect(unrelated)) as db, db:
            db.execute('CREATE TABLE unrelated (data TEXT)')
        original = unrelated.read_bytes()
        with self.assertRaises(ValueError):
            self.revoke(compiled_archive_path=unrelated)
        self.assertEqual(unrelated.read_bytes(), original)
