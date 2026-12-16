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
                self.assertEqual(observe.call_count, 3)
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
                observations = [('pin',), ('changed',)] if phase == 'before' else [('pin',), ('pin',), ('changed',)]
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
