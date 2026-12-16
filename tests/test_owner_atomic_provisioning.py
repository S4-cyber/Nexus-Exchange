"""Offline credential provisioning with real temporary SQLite files."""
import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from nexus_exchange import account_vault, owner_atomic_enrollment as enrollment
from nexus_exchange import owner_passphrase


class AtomicProvisioningTests(TestCase):
    subject = 'a' * 32
    phrase = 'synthetic café fixture only'

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = self.root / 'owner-atomic.sqlite3'
        self.path.touch()
        # Substitute only the Windows-specific observations. Keep real path
        # identity checks, journal observations, transactions and recovery.
        for name in ('_require_windows_acl_volume', '_inspect_windows_storage_handle_dacl'):
            patcher = mock.patch.object(account_vault, name, return_value=True)
            patcher.start()
            self.addCleanup(patcher.stop)

    def prepare(self):
        return enrollment._prepare_native_enrollment(self.root, self.subject)

    def test_prepare_denies_invalid_or_missing_storage_and_never_creates_files(self):
        for root, subject in ((self.root, 'bad subject'), (Path('.'), self.subject),
                              (self.root / '..' / self.root.name, self.subject)):
            with self.subTest(root=root), self.assertRaises(PermissionError):
                enrollment._prepare_native_enrollment(root, subject)
        sidecar = self.path.with_name(self.path.name + '-wal')
        sidecar.write_bytes(b'preserve')
        with self.assertRaises(PermissionError):
            self.prepare()
        self.assertEqual(sidecar.read_bytes(), b'preserve')
        self.assertEqual(self.path.read_bytes(), b'')
        sidecar.unlink()
        self.path.unlink()
        with self.assertRaises(PermissionError):
            self.prepare()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_fresh_plan_and_passphrase_commit_only_disabled_rows(self):
        plan = self.prepare()
        self.assertNotEqual(plan.salt, self.prepare().salt)
        self.assertEqual(len(plan.salt), 32)
        self.assertNotIn(self.subject, repr(plan))
        self.assertEqual(self.path.read_bytes(), b'')
        self.assertIsNone(enrollment._provision_disabled_native_owner(plan, self.phrase))
        expected = hashlib.scrypt(self.phrase.encode(), salt=plan.salt, n=2**17,
                                  r=8, p=1, maxmem=256*1024*1024, dklen=32)
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True)) as db:
            self.assertEqual(db.execute('SELECT * FROM owner_epoch').fetchall(),
                             [(1, self.subject, 1, 0)])
            self.assertEqual(db.execute('SELECT * FROM owner_passphrase').fetchall(),
                             [(1, self.subject, plan.salt, expected, 0)])
            self.assertEqual(db.execute('SELECT * FROM owner_login_claim').fetchall(), [])
        before = self.path.read_bytes()
        self.assertNotIn(self.phrase.encode(), before)
        with self.assertRaises(PermissionError):
            enrollment._provision_disabled_native_owner(plan, self.phrase)
        with self.assertRaises(PermissionError):
            self.prepare()
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_invalid_input_or_unavailable_derivation_never_writes(self):
        plan = self.prepare()
        for phrase in ('too short', 'x' * 257, 'x' * 16 + '\ud800', b'x' * 18, None):
            with self.subTest(kind=type(phrase)), self.assertRaisesRegex(
                    PermissionError, '^OWNER_ATOMIC_ENROLLMENT_UNAVAILABLE$'):
                enrollment._provision_disabled_native_owner(plan, phrase)
        with mock.patch.object(owner_passphrase, '_derive', side_effect=MemoryError):
            with self.assertRaisesRegex(PermissionError, '^OWNER_ATOMIC_ENROLLMENT_UNAVAILABLE$'):
                enrollment._provision_disabled_native_owner(plan, self.phrase)
        self.assertEqual(self.path.read_bytes(), b'')

    def test_replacement_while_deriving_never_receives_rows(self):
        plan = self.prepare()
        original = self.root / 'original'
        def replace(secret, salt):
            self.path.rename(original)
            self.path.touch()
            return bytes(32)
        with mock.patch.object(owner_passphrase, '_derive', side_effect=replace):
            with self.assertRaises(PermissionError):
                enrollment._provision_disabled_native_owner(plan, self.phrase)
        self.assertEqual(original.read_bytes(), b'')
        self.assertEqual(self.path.read_bytes(), b'')

    def test_readback_must_use_original_file_even_for_byte_identical_copy(self):
        plan = self.prepare()
        write = enrollment._initialize_precreated_native_file
        def replace_after_close(*args, **kwargs):
            write(*args, **kwargs)
            original = self.path.rename(self.root / 'original')
            self.path.write_bytes(original.read_bytes())
        with mock.patch.object(enrollment, '_initialize_precreated_native_file',
                               side_effect=replace_after_close):
            with self.assertRaises(PermissionError):
                enrollment._provision_disabled_native_owner(plan, self.phrase)
        self.assertEqual(self.path.read_bytes(), (self.root / 'original').read_bytes())

    def test_readback_rejects_changed_rows_without_rewriting_them(self):
        plan = self.prepare()
        write = enrollment._initialize_precreated_native_file
        def change_after_close(*args, **kwargs):
            write(*args, **kwargs)
            with closing(sqlite3.connect(self.path, isolation_level=None)) as db:
                db.execute('UPDATE owner_passphrase SET failures=1')
        with mock.patch.object(enrollment, '_initialize_precreated_native_file',
                               side_effect=change_after_close):
            with self.assertRaises(PermissionError):
                enrollment._provision_disabled_native_owner(plan, self.phrase)
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True)) as db:
            self.assertEqual(db.execute('SELECT failures FROM owner_passphrase').fetchall(), [(1,)])
            self.assertEqual(db.execute('SELECT enabled FROM owner_epoch').fetchall(), [(0,)])

    def test_unavailable_confirmation_preserves_independently_reconcilable_commit(self):
        plan = self.prepare()
        with mock.patch.object(enrollment, '_reconcile_precreated_native_file',
                               side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                enrollment._provision_disabled_native_owner(plan, self.phrase)
        before = self.path.read_bytes()
        self.assertIsNone(enrollment._review_disabled_native_owner(plan, self.phrase))
        self.assertEqual(self.path.read_bytes(), before)

    def test_uncertain_writer_result_requires_separate_read_only_reconciliation(self):
        plan = self.prepare()
        write = enrollment._initialize_precreated_native_file
        attempts = []

        def uncertain(*args, **kwargs):
            attempts.append('write')
            write(*args, **kwargs)
            raise sqlite3.OperationalError('synthetic failure after commit')

        def unexpected_confirmation(*args, **kwargs):
            self.fail('no implicit confirmation after an uncertain write')

        with mock.patch.object(enrollment, '_initialize_precreated_native_file', uncertain), \
                mock.patch.object(enrollment, '_reconcile_precreated_native_file',
                                  unexpected_confirmation):
            with self.assertRaisesRegex(PermissionError, '^OWNER_ATOMIC_ENROLLMENT_UNAVAILABLE$'):
                enrollment._provision_disabled_native_owner(plan, self.phrase)
        self.assertEqual(attempts, ['write'])
        before = self.path.read_bytes()
        self.assertIsNone(enrollment._review_disabled_native_owner(plan, self.phrase))
        self.assertEqual(self.path.read_bytes(), before)

    def test_independent_review_rejects_wrong_phrase_and_identical_copy(self):
        plan = self.prepare()
        enrollment._provision_disabled_native_owner(plan, self.phrase)
        before = self.path.read_bytes()
        with self.assertRaisesRegex(PermissionError, '^OWNER_ATOMIC_ENROLLMENT_UNAVAILABLE$'):
            enrollment._review_disabled_native_owner(plan, self.phrase + ' wrong')
        self.assertEqual(self.path.read_bytes(), before)
        self.path.rename(self.root / 'original')
        self.path.write_bytes(before)
        with self.assertRaises(PermissionError):
            enrollment._review_disabled_native_owner(plan, self.phrase)
        self.assertEqual(self.path.read_bytes(), before)

    def test_independent_review_fails_once_without_entering_writer(self):
        plan = self.prepare()
        enrollment._provision_disabled_native_owner(plan, self.phrase)
        before = self.path.read_bytes()
        modes = []

        def fail_reader(database, **kwargs):
            modes.append(database.partition('?')[2])
            raise sqlite3.OperationalError('synthetic interrupted reader')

        with mock.patch.object(sqlite3, 'connect', fail_reader):
            with self.assertRaisesRegex(PermissionError, '^OWNER_ATOMIC_ENROLLMENT_UNAVAILABLE$'):
                enrollment._review_disabled_native_owner(plan, self.phrase)
        self.assertEqual(modes, ['mode=ro'])
        self.assertEqual(self.path.read_bytes(), before)

    def test_invalid_plan_never_opens_sqlite_or_derives_a_verifier(self):
        from dataclasses import replace

        plan = self.prepare()
        def unexpected(*args, **kwargs):
            self.fail('invalid plan reached derivation or SQLite')

        with mock.patch.object(owner_passphrase, '_derive', unexpected), \
                mock.patch.object(sqlite3, 'connect', unexpected):
            for bad in (None, replace(plan, pin=()), replace(plan, salt=b''),
                        replace(plan, pin=list(plan.pin)), replace(plan, subject='')):
                for entry in (enrollment._provision_disabled_native_owner,
                              enrollment._review_disabled_native_owner):
                    with self.subTest(method=entry.__name__), self.assertRaisesRegex(
                            PermissionError, '^OWNER_ATOMIC_ENROLLMENT_UNAVAILABLE$'):
                        entry(bad, self.phrase)
