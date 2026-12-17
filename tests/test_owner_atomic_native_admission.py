import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from nexus_exchange import owner_atomic_enrollment as enrollment


class NativeAtomicAdmissionTests(TestCase):
    subject = 'a' * 32
    salt = bytes(32)
    verifier = bytes(range(32))

    def initialize(self, root):
        return enrollment._initialize_precreated_native_file(
            root, self.subject, self.salt, self.verifier)

    def test_precreated_file_commits_disabled_and_never_reenrolls(self):
        with TemporaryDirectory() as root:
            path = Path(root) / 'owner-atomic.sqlite3'
            path.touch()
            with mock.patch.object(enrollment, '_observe_native_atomic_target', return_value=('pin',)) as observe:
                self.assertIsNone(self.initialize(root))
                self.assertEqual(observe.call_count, 4)
                self.assertEqual(observe.call_args_list[2], mock.call(path, during_write=True))
                before = path.read_bytes()
                with self.assertRaises(PermissionError):
                    self.initialize(root)
                self.assertEqual(path.read_bytes(), before)
            with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
                self.assertEqual(db.execute('SELECT revision, enabled FROM owner_epoch').fetchone(), (1, 0))
                self.assertEqual(db.execute('SELECT count(*) FROM owner_login_claim').fetchone(), (0,))
                self.assertEqual(db.execute('SELECT failures FROM owner_passphrase').fetchone(), (0,))

    def test_missing_file_and_denied_profile_do_not_create_or_write(self):
        with TemporaryDirectory() as root:
            path = Path(root) / 'owner-atomic.sqlite3'
            with mock.patch.object(enrollment, '_observe_native_atomic_target', return_value=('pin',)):
                with self.assertRaises(PermissionError):
                    self.initialize(root)
                self.assertFalse(path.exists())
            path.touch()
            with mock.patch.object(enrollment, '_observe_native_atomic_target', side_effect=PermissionError):
                with self.assertRaises(PermissionError):
                    self.initialize(root)
            self.assertEqual(path.read_bytes(), b'')

    def test_changed_observation_before_and_after_commit_denies(self):
        for phase in ('before', 'after'):
            with self.subTest(phase=phase), TemporaryDirectory() as root:
                path = Path(root) / 'owner-atomic.sqlite3'
                path.touch()
                observations = [('pin',), ('changed',)] if phase == 'before' else [('pin',)] * 3 + [('changed',)]
                with mock.patch.object(enrollment, '_observe_native_atomic_target', side_effect=observations):
                    with self.assertRaises(PermissionError):
                        self.initialize(root)
                if phase == 'before':
                    self.assertEqual(path.read_bytes(), b'')
                else:
                    db = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
                    try:
                        self.assertEqual(db.execute('SELECT revision, enabled FROM owner_epoch').fetchone(), (1, 0))
                    finally:
                        db.close()

    def test_real_observer_denies_sidecars_and_nonmatching_profile(self):
        from nexus_exchange import account_vault, owner_authorization_epoch
        with TemporaryDirectory() as root:
            path = Path(root) / 'owner-atomic.sqlite3'
            path.touch()
            with mock.patch.object(owner_authorization_epoch, '_check_epoch_path'), \
                    mock.patch.object(account_vault, '_require_windows_acl_volume'), \
                    mock.patch.object(account_vault, '_inspect_windows_storage_handle_dacl', return_value=True) as acl:
                pin = enrollment._observe_native_atomic_target(path)
                self.assertEqual(len(pin), len(path.parents) + 1)
                self.assertEqual(acl.call_count, 2)
                sidecar = path.with_name(path.name + '-wal')
                sidecar.touch()
                with self.assertRaises(PermissionError):
                    enrollment._observe_native_atomic_target(path)
                sidecar.unlink()
                acl.return_value = False
                with self.assertRaises(PermissionError):
                    enrollment._observe_native_atomic_target(path)


    def reconcile(self, root):
        return enrollment._reconcile_precreated_native_file(
            root, self.subject, self.salt, self.verifier)

    def test_reconcile_success_and_denied_identity(self):
        with TemporaryDirectory() as root:
            path = Path(root) / 'owner-atomic.sqlite3'
            path.touch()
            with mock.patch.object(enrollment, '_observe_native_atomic_target', return_value=('pin',)):
                self.initialize(root)
                before = path.read_bytes()
                self.assertIsNone(self.reconcile(root))
            for phase in (1, 2, 3):
                with self.subTest(phase=phase):
                    observations = [('pin',)] * phase + [('changed',)]
                    with mock.patch.object(enrollment, '_observe_native_atomic_target', side_effect=observations):
                        with self.assertRaises(PermissionError):
                            self.reconcile(root)
                    self.assertEqual(path.read_bytes(), before)
            for suffix in ('-journal', '-wal', '-shm'):
                self.assertFalse(path.with_name(path.name + suffix).exists())

    def test_reconcile_rejects_missing_empty_and_wal_before_connect(self):
        with TemporaryDirectory() as root:
            path = Path(root) / 'owner-atomic.sqlite3'
            with mock.patch.object(enrollment, '_observe_native_atomic_target', return_value=('pin',)):
                path.touch()
                self.initialize(root)
                with closing(sqlite3.connect(path)) as db:
                    self.assertEqual(db.execute('PRAGMA journal_mode=WAL').fetchone(), ('wal',))
                wal_body = path.read_bytes()
                self.assertEqual(wal_body[18:20], b'\x02\x02')
                path.unlink()
                with mock.patch.object(enrollment.sqlite3, 'connect') as connect:
                    for body in (None, b'', wal_body):
                        if body is not None:
                            path.write_bytes(body)
                        with self.assertRaises(PermissionError):
                            self.reconcile(root)
                        if body is None:
                            self.assertFalse(path.exists())
                        else:
                            self.assertEqual(path.read_bytes(), body)
                    connect.assert_not_called()

    def test_reconcile_readonly_connection_and_changed_rows(self):
        with TemporaryDirectory() as root:
            path = Path(root) / 'owner-atomic.sqlite3'
            path.touch()
            with mock.patch.object(enrollment, '_observe_native_atomic_target', return_value=('pin',)):
                self.initialize(root)
                actual = enrollment._verify_disabled_enrollment
                def verify(db, *args):
                    with self.assertRaises(sqlite3.OperationalError):
                        db.execute('UPDATE owner_epoch SET enabled=1')
                    actual(db, *args)
                with mock.patch.object(enrollment, '_verify_disabled_enrollment', side_effect=verify):
                    self.reconcile(root)
                with closing(sqlite3.connect(path)) as db:
                    db.execute('UPDATE owner_epoch SET enabled=1')
                    db.commit()
                before = path.read_bytes()
                with self.assertRaises(PermissionError):
                    self.reconcile(root)
                self.assertEqual(path.read_bytes(), before)


    def test_sidecar_observation_distinguishes_absence_from_io_failure(self):
        import errno
        import os
        with TemporaryDirectory() as root:
            path = Path(root) / 'owner-atomic.sqlite3'
            path.touch()
            enrollment._require_absent_atomic_sidecars(path)
            actual = os.lstat
            for suffix in ('-journal', '-wal', '-shm'):
                sidecar = path.with_name(path.name + suffix)
                sidecar.write_bytes(b'fixture')
                with self.assertRaises(PermissionError):
                    enrollment._require_absent_atomic_sidecars(path)
                self.assertEqual(sidecar.read_bytes(), b'fixture')
                sidecar.unlink()
                for error in (PermissionError(errno.EACCES, 'denied'),
                              OSError(errno.EIO, 'io failure'),
                              NotADirectoryError(errno.ENOTDIR, 'not directory')):
                    with self.subTest(suffix=suffix, error=type(error).__name__):
                        def fail(candidate, *args, **kwargs):
                            if os.fspath(candidate) == str(path) + suffix:
                                raise error
                            return actual(candidate, *args, **kwargs)
                        with mock.patch.object(os, 'lstat', side_effect=fail):
                            with self.assertRaisesRegex(PermissionError, '^OWNER_ATOMIC_ENROLLMENT_UNAVAILABLE$'):
                                enrollment._require_absent_atomic_sidecars(path)
            self.assertEqual(path.read_bytes(), b'')

    def test_sidecar_observation_failure_denies_both_native_entrypoints(self):
        import errno
        import os
        from nexus_exchange import account_vault, owner_authorization_epoch
        with TemporaryDirectory() as root:
            path = Path(root) / 'owner-atomic.sqlite3'
            path.touch()
            actual = os.lstat
            def fail(candidate, *args, **kwargs):
                if os.fspath(candidate) == str(path) + '-wal':
                    raise OSError(errno.EIO, 'io failure')
                return actual(candidate, *args, **kwargs)
            with mock.patch.object(owner_authorization_epoch, '_check_epoch_path'), \
                    mock.patch.object(account_vault, '_require_windows_acl_volume'), \
                    mock.patch.object(account_vault, '_inspect_windows_storage_handle_dacl', return_value=True), \
                    mock.patch.object(os, 'lstat', side_effect=fail), \
                    mock.patch.object(enrollment.sqlite3, 'connect') as connect:
                for entrypoint in (self.initialize, self.reconcile):
                    with self.assertRaisesRegex(PermissionError, '^OWNER_ATOMIC_ENROLLMENT_UNAVAILABLE$'):
                        entrypoint(root)
                connect.assert_not_called()
            self.assertEqual(path.read_bytes(), b'')


    def test_initial_header_bounds_and_page_sizes(self):
        for size in (512, 4096, 65536):
            with self.subTest(size=size), TemporaryDirectory() as root:
                path = Path(root) / 'owner-atomic.sqlite3'
                with closing(sqlite3.connect(path, isolation_level=None)) as db:
                    db.execute(f'PRAGMA page_size={size}')
                    enrollment._initialize_disabled_rows(
                        db, self.subject, self.salt, self.verifier)
                before = path.read_bytes()
                enrollment._require_bounded_initial_header(path)
                self.assertEqual(path.read_bytes(), before)
                mutations = (
                    before + b'\0',
                    before[:-1],
                    before[:28] + b'\0' * 4 + before[32:],
                    before[:92] + bytes([before[92] ^ 1]) + before[93:],
                    before[:16] + b'\x00\x03' + before[18:],
                    before + b'\0' * (1024 * 1024),
                )
                for body in mutations:
                    path.write_bytes(body)
                    with self.assertRaises(PermissionError):
                        enrollment._require_bounded_initial_header(path)
                    self.assertEqual(path.read_bytes(), body)

    def test_reconcile_rejects_incomplete_initial_file_before_sqlite(self):
        with TemporaryDirectory() as root:
            path = Path(root) / 'owner-atomic.sqlite3'
            path.touch()
            with mock.patch.object(enrollment, '_observe_native_atomic_target', return_value=('pin',)):
                self.initialize(root)
                before = path.read_bytes()
                with mock.patch.object(enrollment.sqlite3, 'connect') as connect:
                    for body in (before[:-1], before + b'\0', before + b'\0' * (1024 * 1024)):
                        path.write_bytes(body)
                        with self.assertRaisesRegex(PermissionError, '^OWNER_ATOMIC_ENROLLMENT_UNAVAILABLE$'):
                            self.reconcile(root)
                        self.assertEqual(path.read_bytes(), body)
                    connect.assert_not_called()


    def test_changed_precommit_observation_rolls_back(self):
        with TemporaryDirectory() as root:
            path = Path(root) / 'owner-atomic.sqlite3'
            path.touch()
            with mock.patch.object(enrollment, '_observe_native_atomic_target',
                                   side_effect=[('pin',), ('pin',), ('changed',)]) as observe:
                with self.assertRaisesRegex(PermissionError, '^OWNER_ATOMIC_ENROLLMENT_UNAVAILABLE$'):
                    self.initialize(root)
                self.assertEqual(observe.call_args_list[-1], mock.call(path, during_write=True))
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute('SELECT name FROM sqlite_master').fetchall(), [])
            for suffix in ('-journal', '-wal', '-shm'):
                self.assertFalse(path.with_name(path.name + suffix).exists())

    def test_owned_write_only_admits_regular_single_link_rollback_journal(self):
        with TemporaryDirectory() as root:
            path = Path(root) / 'owner-atomic.sqlite3'
            path.touch()
            journal = path.with_name(path.name + '-journal')
            journal.write_bytes(b'fixture')
            with self.assertRaises(PermissionError):
                enrollment._require_absent_atomic_sidecars(path)
            enrollment._require_absent_atomic_sidecars(path, allow_rollback_journal=True)
            for suffix in ('-wal', '-shm'):
                sidecar = path.with_name(path.name + suffix)
                sidecar.write_bytes(b'fixture')
                with self.assertRaises(PermissionError):
                    enrollment._require_absent_atomic_sidecars(path, allow_rollback_journal=True)
                self.assertEqual(sidecar.read_bytes(), b'fixture')
                sidecar.unlink()
            journal.unlink()
            journal.mkdir()
            with self.assertRaises(PermissionError):
                enrollment._require_absent_atomic_sidecars(path, allow_rollback_journal=True)
            journal.rmdir()
            journal.write_bytes(b'fixture')
            hard = path.with_name('journal-hardlink')
            hard.hardlink_to(journal)
            with self.assertRaises(PermissionError):
                enrollment._require_absent_atomic_sidecars(path, allow_rollback_journal=True)
            self.assertEqual(journal.read_bytes(), b'fixture')

    def test_present_owned_journal_requires_separate_handle_profile(self):
        from nexus_exchange import account_vault, owner_authorization_epoch
        with TemporaryDirectory() as root:
            path = Path(root) / 'owner-atomic.sqlite3'
            path.touch()
            journal = path.with_name(path.name + '-journal')
            journal.write_bytes(b'fixture')
            with mock.patch.object(owner_authorization_epoch, '_check_epoch_path'), \
                    mock.patch.object(account_vault, '_require_windows_acl_volume'), \
                    mock.patch.object(account_vault, '_inspect_windows_storage_handle_dacl',
                                      return_value=True) as acl:
                enrollment._observe_native_atomic_target(path, during_write=True)
                self.assertEqual(acl.call_args_list[-1],
                                 mock.call(str(journal), _inherited_file_profile=True))
                acl.side_effect = [True, True, False]
                with self.assertRaises(PermissionError):
                    enrollment._observe_native_atomic_target(path, during_write=True)
                acl.side_effect = [True, True, PermissionError('fixture')]
                with self.assertRaises(PermissionError):
                    enrollment._observe_native_atomic_target(path, during_write=True)
            self.assertEqual(journal.read_bytes(), b'fixture')
            self.assertEqual(path.read_bytes(), b'')

    def test_journal_replaced_during_final_sidecar_observation_denies(self):
        from nexus_exchange import account_vault, owner_authorization_epoch
        with TemporaryDirectory() as root:
            path = Path(root) / 'owner-atomic.sqlite3'
            path.touch()
            journal = path.with_name(path.name + '-journal')
            journal.write_bytes(b'original')
            held = path.with_name('held-original')
            actual = enrollment._require_absent_atomic_sidecars
            calls = 0
            def replace(candidate, **kwargs):
                nonlocal calls
                calls += 1
                if calls == 2:
                    journal.rename(held)
                    journal.write_bytes(b'replacement')
                return actual(candidate, **kwargs)
            with mock.patch.object(owner_authorization_epoch, '_check_epoch_path'), \
                    mock.patch.object(account_vault, '_require_windows_acl_volume'), \
                    mock.patch.object(account_vault, '_inspect_windows_storage_handle_dacl',
                                      return_value=True), \
                    mock.patch.object(enrollment, '_require_absent_atomic_sidecars', side_effect=replace):
                with self.assertRaisesRegex(PermissionError, '^OWNER_ATOMIC_ENROLLMENT_UNAVAILABLE$'):
                    enrollment._observe_native_atomic_target(path, during_write=True)
            self.assertEqual(calls, 2)
            self.assertEqual(held.read_bytes(), b'original')
            self.assertEqual(journal.read_bytes(), b'replacement')
            self.assertEqual(path.read_bytes(), b'')

    def test_owned_write_requires_present_rollback_journal(self):
        from nexus_exchange import account_vault, owner_authorization_epoch
        with TemporaryDirectory() as root:
            path = Path(root) / 'owner-atomic.sqlite3'
            path.touch()
            with mock.patch.object(owner_authorization_epoch, '_check_epoch_path'), \
                    mock.patch.object(account_vault, '_require_windows_acl_volume'), \
                    mock.patch.object(account_vault, '_inspect_windows_storage_handle_dacl',
                                      return_value=True) as acl:
                pin = enrollment._observe_native_atomic_target(path)
                with self.assertRaisesRegex(PermissionError, '^OWNER_ATOMIC_ENROLLMENT_UNAVAILABLE$'):
                    enrollment._observe_native_atomic_target(path, during_write=True)
                self.assertEqual(acl.call_count, 4)
                self.assertEqual(enrollment._observe_native_atomic_target(path), pin)
            self.assertEqual(path.read_bytes(), b'')


    def test_incompatible_default_owner_denies_before_sqlite_open(self):
        from nexus_exchange import account_vault, owner_authorization_epoch
        with TemporaryDirectory() as root:
            path = Path(root) / 'owner-atomic.sqlite3'
            path.touch()
            def inspect(candidate, **kwargs):
                return not kwargs.get('_require_default_owner', False)
            with mock.patch.object(owner_authorization_epoch, '_check_epoch_path'), \
                    mock.patch.object(account_vault, '_require_windows_acl_volume'), \
                    mock.patch.object(account_vault, '_inspect_windows_storage_handle_dacl',
                                      side_effect=inspect) as acl, \
                    mock.patch.object(enrollment.sqlite3, 'connect') as connect:
                with self.assertRaisesRegex(PermissionError, '^OWNER_ATOMIC_ENROLLMENT_UNAVAILABLE$'):
                    self.initialize(root)
                acl.assert_called_once_with(str(path.parent), _strict_profile=True,
                                            _require_default_owner=True)
                connect.assert_not_called()
            self.assertEqual(path.read_bytes(), b'')

    def test_default_owner_rechecked_before_initial_rows(self):
        with TemporaryDirectory() as root:
            path = Path(root) / 'owner-atomic.sqlite3'
            path.touch()
            checks = []
            def observe(candidate, *, require_default_owner=False):
                if require_default_owner:
                    checks.append(candidate)
                    if len(checks) == 2:
                        raise PermissionError('fixture')
                return ('pin',)
            with mock.patch.object(enrollment, '_observe_native_atomic_target', side_effect=observe), \
                    mock.patch.object(enrollment, '_initialize_disabled_rows') as rows:
                with self.assertRaisesRegex(PermissionError, '^OWNER_ATOMIC_ENROLLMENT_UNAVAILABLE$'):
                    self.initialize(root)
                rows.assert_not_called()
            self.assertEqual(checks, [path, path])
            self.assertEqual(path.read_bytes(), b'')
