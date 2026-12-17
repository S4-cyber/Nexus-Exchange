import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from nexus_exchange.owner_atomic_enrollment import (
    _initialize_disabled_rows, _verify_disabled_enrollment,
)


class DisabledRecoveryConcurrencyTests(TestCase):
    subject = 'a' * 32
    salt = bytes(32)
    verifier = bytes(range(32))

    def test_wal_concurrent_commit_denies_stale_disabled_snapshot(self):
        for phase in ('read', 'commit'):
            with self.subTest(phase=phase), TemporaryDirectory() as root:
                path = Path(root) / 'candidate.sqlite3'
                writer = sqlite3.connect(path, isolation_level=None, timeout=1)
                reader = None
                try:
                    self.assertEqual(writer.execute('PRAGMA journal_mode=WAL').fetchone(), ('wal',))
                    _initialize_disabled_rows(writer, self.subject, self.salt, self.verifier)
                    reader = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True,
                                             isolation_level=None, timeout=1)
                    writes = []

                    def interleave(action, arg1, arg2, database, trigger):
                        if not writes and ((phase == 'read' and action == sqlite3.SQLITE_READ
                                            and arg1 == 'owner_passphrase')
                                           or (phase == 'commit' and action == sqlite3.SQLITE_TRANSACTION
                                               and arg1 == 'COMMIT')):
                            writer.execute('UPDATE owner_epoch SET revision=2')
                            writes.append(True)
                        return sqlite3.SQLITE_OK

                    reader.set_authorizer(interleave)
                    with self.assertRaises(PermissionError):
                        _verify_disabled_enrollment(reader, self.subject, self.salt, self.verifier)
                    self.assertEqual(writes, [True])
                    self.assertFalse(reader.in_transaction)
                    self.assertEqual(writer.execute('SELECT revision, enabled FROM owner_epoch').fetchone(),
                                     (2, 0))
                finally:
                    if reader is not None:
                        reader.close()
                    writer.close()

    def test_unchanged_wal_snapshot_confirms_and_missing_version_denies(self):
        with TemporaryDirectory() as root:
            path = Path(root) / 'candidate.sqlite3'
            writer = sqlite3.connect(path, isolation_level=None)
            reader = None
            try:
                self.assertEqual(writer.execute('PRAGMA journal_mode=WAL').fetchone(), ('wal',))
                _initialize_disabled_rows(writer, self.subject, self.salt, self.verifier)
                reader = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, isolation_level=None)
                self.assertIsNone(_verify_disabled_enrollment(reader, self.subject, self.salt, self.verifier))
                reader.close()
                reader = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, isolation_level=None)
                denied = []

                def block_version(action, arg1, arg2, database, trigger):
                    if action == sqlite3.SQLITE_PRAGMA and arg1 == 'data_version':
                        denied.append(True)
                        return sqlite3.SQLITE_DENY
                    return sqlite3.SQLITE_OK

                reader.set_authorizer(block_version)
                with self.assertRaises(PermissionError):
                    _verify_disabled_enrollment(reader, self.subject, self.salt, self.verifier)
                self.assertEqual(denied, [True])
                self.assertFalse(reader.in_transaction)
                self.assertEqual(writer.execute('SELECT revision, enabled FROM owner_epoch').fetchone(),
                                 (1, 0))
            finally:
                if reader is not None:
                    reader.close()
                writer.close()
