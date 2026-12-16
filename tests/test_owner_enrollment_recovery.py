"""Temporary offline fixtures for recovery across an interrupted enrollment."""
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock, skipUnless

from nexus_exchange import account_vault, owner_atomic_enrollment as enrollment
from nexus_exchange import owner_enrollment_recovery as recovery


def _review_on_restart(root):
    """Fresh interpreter, real Windows DPAPI and the same synthetic identity."""
    with mock.patch.object(account_vault, '_require_windows_acl_volume', return_value=True), \
            mock.patch.object(account_vault, '_inspect_windows_storage_handle_dacl', return_value=True):
        recovery._review_recoverable_native_owner(
            root, EnrollmentRecoveryTests.subject, EnrollmentRecoveryTests.phrase)


class EnrollmentRecoveryTests(TestCase):
    subject = 'a' * 32
    phrase = 'synthetic recovery fixture'

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.database = self.root / 'owner-atomic.sqlite3'
        self.record = self.root / 'owner-atomic.plan.dpapi'
        self.database.touch()
        # Use real files, identity observations, SQLite and scrypt. Only the
        # native Windows checks are replaced in these portable cases.
        for name in ('_require_windows_acl_volume', '_inspect_windows_storage_handle_dacl'):
            patcher = mock.patch.object(account_vault, name, return_value=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.plaintexts = {}

    def fixture_protection(self, value, encrypt):
        if encrypt:
            token = b'opaque fixture ' + bytes([len(self.plaintexts)])
            self.plaintexts[token] = value
            return token
        if value not in self.plaintexts:
            raise ValueError('unknown fixture')
        return self.plaintexts[value]

    def provision(self):
        return recovery._provision_recoverable_native_owner(self.root, self.subject, self.phrase)

    def review(self):
        return recovery._review_recoverable_native_owner(self.root, self.subject, self.phrase)

    def contents(self):
        return {p.name: p.read_bytes() for p in self.root.iterdir()}

    def test_uncertain_commit_can_be_reviewed_from_disk_without_caller_plan(self):
        original = enrollment._initialize_precreated_native_file

        def interrupted(*args, **kwargs):
            self.assertIn(self.record.read_bytes(), self.plaintexts)
            original(*args, **kwargs)
            raise sqlite3.OperationalError('synthetic lost acknowledgement')

        with mock.patch.object(account_vault, '_crypt', self.fixture_protection):
            with mock.patch.object(enrollment, '_initialize_precreated_native_file', interrupted):
                with self.assertRaises(PermissionError):
                    self.provision()
            before = self.contents()
            self.assertIsNone(self.review())
            self.assertEqual(self.contents(), before)
        with closing(sqlite3.connect(self.database.as_uri() + '?mode=ro', uri=True)) as db:
            self.assertEqual(db.execute('SELECT revision, enabled FROM owner_epoch').fetchall(), [(1, 0)])
            self.assertEqual(db.execute('SELECT * FROM owner_login_claim').fetchall(), [])
            salt, verifier = db.execute('SELECT salt,verifier FROM owner_passphrase').fetchone()
        payload = self.plaintexts[self.record.read_bytes()]
        self.assertIn(salt, payload)
        for value in (self.phrase.encode(), verifier, self.subject.encode(), str(self.root).encode()):
            self.assertNotIn(value, payload)
        self.assertNotIn(salt, self.record.read_bytes())

    def test_preexisting_record_is_never_overwritten_or_used_for_new_enrollment(self):
        self.record.write_bytes(b'preserve')
        before = self.contents()
        with mock.patch.object(account_vault, '_crypt', self.fixture_protection):
            with self.assertRaises(PermissionError):
                self.provision()
        self.assertEqual(self.contents(), before)

    def test_sync_failure_stops_before_sqlite_and_does_not_retry(self):
        with mock.patch.object(account_vault, '_crypt', self.fixture_protection), \
                mock.patch.object(os, 'fsync', side_effect=OSError('sync failed')):
            with self.assertRaises(PermissionError):
                self.provision()
        self.assertEqual(self.database.read_bytes(), b'')
        self.assertTrue(self.record.exists())
        before = self.contents()
        with mock.patch.object(account_vault, '_crypt', self.fixture_protection):
            with self.assertRaises(PermissionError):
                self.provision()
        self.assertEqual(self.contents(), before)

    def test_protect_and_readback_failures_leave_database_empty(self):
        for stage in (True, False):
            def fail(value, encrypt):
                if encrypt is stage:
                    raise OSError('synthetic storage failure')
                return self.fixture_protection(value, encrypt)
            with self.subTest(stage=stage), mock.patch.object(account_vault, '_crypt', fail):
                with self.assertRaisesRegex(PermissionError, '^OWNER_ATOMIC_ENROLLMENT_UNAVAILABLE$'):
                    self.provision()
                self.assertEqual(self.database.read_bytes(), b'')
                self.record.unlink(missing_ok=True)

    def _assert_precommit_mutation_rolls_back(self, mutate):
        original = enrollment._observe_native_atomic_target
        observed = []

        def observe(*args, **kwargs):
            pin = original(*args, **kwargs)
            if kwargs.get('during_write') is True:
                observed.append(True)
                mutate()
            return pin

        with mock.patch.object(account_vault, '_crypt', self.fixture_protection), \
                mock.patch.object(enrollment, '_observe_native_atomic_target', observe):
            with self.assertRaisesRegex(PermissionError, '^OWNER_ATOMIC_ENROLLMENT_UNAVAILABLE
        with mock.patch.object(account_vault, '_crypt', self.fixture_protection):
            self.assertIsNone(self.provision())
            for content in (b'', b'damaged', b'x' * 65537, None):
                if content is None:
                    self.record.unlink()
                else:
                    self.record.write_bytes(content)
                before = self.contents()
                with self.assertRaises(PermissionError):
                    self.review()
                self.assertEqual(self.contents(), before)

    def test_different_subject_and_identical_file_replacements_are_denied(self):
        with mock.patch.object(account_vault, '_crypt', self.fixture_protection):
            self.provision()
            with self.assertRaises(PermissionError):
                recovery._review_recoverable_native_owner(self.root, 'b'*32, self.phrase)
            for target in (self.record, self.database):
                with self.subTest(name=target.name):
                    original = target.rename(self.root / 'original')
                    target.write_bytes(original.read_bytes())
                    before = self.contents()
                    with self.assertRaises(PermissionError):
                        self.review()
                    self.assertEqual(self.contents(), before)
                    target.unlink()
                    original.rename(target)
            self.assertIsNone(self.review())

    def test_missing_target_and_invalid_passphrase_do_not_create_records(self):
        with mock.patch.object(account_vault, '_crypt', self.fixture_protection):
            with self.assertRaises(PermissionError):
                recovery._provision_recoverable_native_owner(self.root, self.subject, 'short')
            self.database.unlink()
            for action in (self.provision, self.review):
                with self.assertRaises(PermissionError):
                    action()
            self.assertEqual(self.contents(), {})

    @skipUnless(os.name == 'nt', 'requires native Windows DPAPI')
    def test_windows_dpapi_restart_after_lost_commit_acknowledgement_with_simulated_acls(self):
        original = enrollment._initialize_precreated_native_file

        def interrupted(*args, **kwargs):
            original(*args, **kwargs)
            raise sqlite3.OperationalError('synthetic interruption after commit')

        with mock.patch.object(enrollment, '_initialize_precreated_native_file', interrupted):
            with self.assertRaises(PermissionError):
                self.provision()
        before = self.contents()
        # No in-memory plan, salt, verifier or passphrase crosses this boundary.
        result = subprocess.run(
            [sys.executable, '-B', '-c',
             "import sys; sys.path.insert(0, 'tests'); "
             "from test_owner_enrollment_recovery import _review_on_restart; "
             "_review_on_restart(sys.argv[1]); print('review complete')", str(self.root)],
            cwd=Path(__file__).resolve().parents[1], timeout=60,
            stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'review complete')
        self.assertEqual(self.contents(), before)
):
                self.provision()
        self.assertEqual(observed, [True])
        with closing(sqlite3.connect(self.database.as_uri() + '?mode=ro', uri=True)) as db:
            self.assertEqual(db.execute('SELECT name FROM sqlite_master').fetchall(), [])
        self.assertFalse(Path(str(self.database) + '-journal').exists())

    def test_precommit_checkpoint_changed_bytes_roll_back(self):
        self._assert_precommit_mutation_rolls_back(lambda: self.record.write_bytes(b'damaged'))
        self.assertEqual(self.record.read_bytes(), b'damaged')

    def test_precommit_checkpoint_missing_rolls_back(self):
        self._assert_precommit_mutation_rolls_back(lambda: self.record.unlink())
        self.assertFalse(self.record.exists())

    def test_precommit_checkpoint_identical_replacement_rolls_back(self):
        retained = self.root / 'retained-plan'

        def replace():
            self.record.rename(retained)
            self.record.write_bytes(retained.read_bytes())

        self._assert_precommit_mutation_rolls_back(replace)
        self.assertEqual(self.record.read_bytes(), retained.read_bytes())

    def test_missing_or_damaged_plan_never_regenerates_itself(self):
        with mock.patch.object(account_vault, '_crypt', self.fixture_protection):
            self.assertIsNone(self.provision())
            for content in (b'', b'damaged', b'x' * 65537, None):
                if content is None:
                    self.record.unlink()
                else:
                    self.record.write_bytes(content)
                before = self.contents()
                with self.assertRaises(PermissionError):
                    self.review()
                self.assertEqual(self.contents(), before)

    def test_different_subject_and_identical_file_replacements_are_denied(self):
        with mock.patch.object(account_vault, '_crypt', self.fixture_protection):
            self.provision()
            with self.assertRaises(PermissionError):
                recovery._review_recoverable_native_owner(self.root, 'b'*32, self.phrase)
            for target in (self.record, self.database):
                with self.subTest(name=target.name):
                    original = target.rename(self.root / 'original')
                    target.write_bytes(original.read_bytes())
                    before = self.contents()
                    with self.assertRaises(PermissionError):
                        self.review()
                    self.assertEqual(self.contents(), before)
                    target.unlink()
                    original.rename(target)
            self.assertIsNone(self.review())

    def test_missing_target_and_invalid_passphrase_do_not_create_records(self):
        with mock.patch.object(account_vault, '_crypt', self.fixture_protection):
            with self.assertRaises(PermissionError):
                recovery._provision_recoverable_native_owner(self.root, self.subject, 'short')
            self.database.unlink()
            for action in (self.provision, self.review):
                with self.assertRaises(PermissionError):
                    action()
            self.assertEqual(self.contents(), {})

    @skipUnless(os.name == 'nt', 'requires native Windows DPAPI')
    def test_windows_dpapi_restart_after_lost_commit_acknowledgement_with_simulated_acls(self):
        original = enrollment._initialize_precreated_native_file

        def interrupted(*args, **kwargs):
            original(*args, **kwargs)
            raise sqlite3.OperationalError('synthetic interruption after commit')

        with mock.patch.object(enrollment, '_initialize_precreated_native_file', interrupted):
            with self.assertRaises(PermissionError):
                self.provision()
        before = self.contents()
        # No in-memory plan, salt, verifier or passphrase crosses this boundary.
        result = subprocess.run(
            [sys.executable, '-B', '-c',
             "import sys; sys.path.insert(0, 'tests'); "
             "from test_owner_enrollment_recovery import _review_on_restart; "
             "_review_on_restart(sys.argv[1]); print('review complete')", str(self.root)],
            cwd=Path(__file__).resolve().parents[1], timeout=60,
            stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'review complete')
        self.assertEqual(self.contents(), before)
