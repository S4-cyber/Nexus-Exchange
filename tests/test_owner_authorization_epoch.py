import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Thread
from unittest import TestCase

from nexus_exchange.owner_authorization_epoch import OwnerAuthorizationEpoch


class OwnerAuthorizationEpochTests(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'owner.sqlite3'
        self.store = OwnerAuthorizationEpoch(self.path)
        self.subject = 'a' * 32

    def test_missing_never_creates_and_bootstrap_is_disabled(self):
        with self.assertRaises(PermissionError):
            self.store.current(self.subject)
        self.assertFalse(self.path.exists())
        self.assertEqual(self.store.initialize(self.subject), 1)
        self.assertEqual(self.store.current(self.subject), (1, False))
        with self.assertRaises(PermissionError):
            self.store.initialize(self.subject)

    def test_reopen_and_revoke_invalidates_old_generation(self):
        self.store.initialize(self.subject)
        self.assertEqual(self.store.change(self.subject, expected=1, enabled=True), 2)
        other = OwnerAuthorizationEpoch(self.path)
        self.assertEqual(other.current(self.subject), (2, True))
        self.assertEqual(other.change(self.subject, expected=2, enabled=False), 3)
        self.assertEqual(self.store.current(self.subject), (3, False))
        with self.assertRaises(PermissionError):
            self.store.change(self.subject, expected=2, enabled=True)
        self.assertEqual(other.change(self.subject, expected=3, enabled=True), 4)

    def test_invalid_subject_or_types_do_not_mutate(self):
        self.store.initialize(self.subject)
        for subject, revision, enabled in [('b'*32, 1, True), (self.subject, True, True),
                                          (self.subject, 1, 1), (self.subject, 0, True)]:
            with self.subTest(revision=revision, enabled=enabled), self.assertRaises(PermissionError):
                self.store.change(subject, expected=revision, enabled=enabled)
        self.assertEqual(self.store.current(self.subject), (1, False))

    def test_competing_changes_only_one_wins(self):
        self.store.initialize(self.subject)
        gate = Barrier(2)
        results = []
        def worker():
            gate.wait(timeout=3)
            try:
                results.append(self.store.change(self.subject, expected=1, enabled=True))
            except PermissionError:
                results.append('denied')
        threads = [Thread(target=worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(5)
            self.assertFalse(thread.is_alive())
        self.assertCountEqual(results, [2, 'denied'])
        self.assertEqual(self.store.current(self.subject), (2, True))

    def test_missing_row_and_extra_schema_fail_closed(self):
        self.store.initialize(self.subject)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('DELETE FROM owner_epoch')
        with self.assertRaises(PermissionError):
            self.store.current(self.subject)
        with self.assertRaises(PermissionError):
            self.store.initialize(self.subject)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('CREATE TABLE unrelated (id INTEGER)')
        with self.assertRaises(PermissionError):
            self.store.change(self.subject, expected=1, enabled=True)

    def test_exhaustion_and_noop_do_not_wrap_or_reissue(self):
        self.store.initialize(self.subject)
        with self.assertRaises(PermissionError):
            self.store.change(self.subject, expected=1, enabled=False)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('UPDATE owner_epoch SET revision=1000000000')
        with self.assertRaises(PermissionError):
            self.store.change(self.subject, expected=1000000000, enabled=True)
        self.assertEqual(self.store.current(self.subject), (1000000000, False))

    def test_last_generation_reserved_for_revocation(self):
        self.store.initialize(self.subject)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('UPDATE owner_epoch SET revision=999999999')
        with self.assertRaises(PermissionError):
            self.store.change(self.subject, expected=999999999, enabled=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('UPDATE owner_epoch SET enabled=1')
        self.assertEqual(self.store.change(self.subject, expected=999999999, enabled=False), 1000000000)
        self.assertEqual(self.store.current(self.subject), (1000000000, False))

    def test_trigger_denied_without_mutation(self):
        self.store.initialize(self.subject)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('CREATE TRIGGER stop_update BEFORE UPDATE ON owner_epoch BEGIN SELECT RAISE(IGNORE); END')
        with self.assertRaises(PermissionError):
            self.store.change(self.subject, expected=1, enabled=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('DROP TRIGGER stop_update')
        self.assertEqual(self.store.current(self.subject), (1, False))
