"""Owned fixture checks for final-entry backup path admission."""
import stat
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from nexus_exchange.database_backup import _directory, _regular


class BackupPathPolicyTests(unittest.TestCase):
    def test_directory_reparse_attribute_denied_even_if_not_symlink(self):
        path = Mock()
        path.is_dir.return_value = True
        path.is_symlink.return_value = False
        path.lstat.return_value = SimpleNamespace(
            st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        with patch('nexus_exchange.database_backup._path', return_value=path):
            with self.assertRaisesRegex(ValueError, 'existing local directory required'):
                _directory('fixture')

    def test_regular_reparse_attribute_denied_even_if_regular_mode(self):
        path = Mock()
        path.lstat.return_value = SimpleNamespace(
            st_mode=stat.S_IFREG, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        with self.assertRaisesRegex(ValueError, 'regular local backup file required'):
            _regular(path)

    def test_real_ordinary_entries_admitted(self):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            file = root / 'fixture.db'
            file.write_bytes(b'fixture')
            self.assertEqual(_directory(root), root)
            self.assertEqual(_regular(file).st_size, 7)
            with self.assertRaises(ValueError):
                _directory(file)
            with self.assertRaises(ValueError):
                _regular(root)

    def test_final_symlink_entries_denied(self):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            folder = root / 'folder'
            folder.mkdir()
            file = root / 'fixture.db'
            file.write_bytes(b'fixture')
            linked_dir, linked_file = root / 'linked-dir', root / 'linked-file'
            try:
                linked_dir.symlink_to(folder, target_is_directory=True)
                linked_file.symlink_to(file)
            except (OSError, NotImplementedError):
                self.skipTest('symlink creation unavailable')
            with self.assertRaises(ValueError):
                _directory(linked_dir)
            with self.assertRaises(ValueError):
                _regular(linked_file)


if __name__ == '__main__':
    unittest.main()
