"""Enrollment refuses redirected directory paths before creating any state."""
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from nexus_exchange import owner_passphrase as auth


class OwnerEnrollmentPathTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.parent = self.root / 'parent'
        self.parent.mkdir()
        self.target = self.parent / 'target'
        self.target.mkdir()

    def enroll(self, path):
        auth._initialize_disabled_owner(path, 'a'*32, 'synthetic enrollment passphrase')

    def test_reparse_point_leaf_or_ancestor_denies_before_creation(self):
        original = Path.lstat
        for flag_leaf in (True, False):
            with self.subTest(flag_leaf=flag_leaf), TemporaryDirectory(dir=self.root) as raw:
                parent = Path(raw)
                target = parent / 'target'
                target.mkdir()
                flagged = target if flag_leaf else parent

                def metadata(path, *args, **kwargs):
                    if path == flagged:
                        return SimpleNamespace(st_mode=stat.S_IFDIR,
                                               st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
                    return original(path, *args, **kwargs)

                with patch.object(Path, 'lstat', metadata):
                    with self.assertRaises(PermissionError):
                        self.enroll(target)
                self.assertEqual(list(target.iterdir()), [])

    def test_symlink_ancestor_denies_before_creation(self):
        alias = self.root / 'alias'
        try:
            alias.symlink_to(self.parent, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest('directory symlink creation unavailable')
        with self.assertRaises(PermissionError):
            self.enroll(alias / 'target')
        self.assertEqual(list(self.target.iterdir()), [])

    def test_parent_traversal_denies_before_creation(self):
        with self.assertRaises(PermissionError):
            self.enroll(self.target / '..' / 'target')
        self.assertEqual(list(self.target.iterdir()), [])
