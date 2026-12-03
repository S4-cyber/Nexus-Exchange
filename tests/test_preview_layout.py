import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from nexus_exchange.preview_layout import check_exact_layout


class PreviewLayoutTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.names = frozenset({"NexusExchange.exe", "PREVIEW.json"})
        for name in self.names:
            (self.path / name).write_bytes(b"synthetic")

    def test_exact_files_pass(self):
        check_exact_layout(self.path, self.names)

    def test_extra_missing_and_case_changed_entries_rejected(self):
        extra = self.path / "unexpected.bin"
        extra.touch()
        with self.assertRaisesRegex(ValueError, "layout"):
            check_exact_layout(self.path, self.names)
        extra.unlink()
        (self.path / "PREVIEW.json").unlink()
        with self.assertRaisesRegex(ValueError, "layout"):
            check_exact_layout(self.path, self.names)
        (self.path / "preview.json").touch()
        with self.assertRaisesRegex(ValueError, "layout"):
            check_exact_layout(self.path, self.names)

    def test_expected_name_cannot_be_a_directory(self):
        (self.path / "PREVIEW.json").unlink()
        (self.path / "PREVIEW.json").mkdir()
        with self.assertRaisesRegex(ValueError, "layout"):
            check_exact_layout(self.path, self.names)

    def test_expected_name_cannot_be_a_symlink(self):
        (self.path / "PREVIEW.json").unlink()
        try:
            (self.path / "PREVIEW.json").symlink_to(self.path / "NexusExchange.exe")
        except OSError:
            self.skipTest("symlinks unavailable")
        with self.assertRaisesRegex(ValueError, "layout"):
            check_exact_layout(self.path, self.names)

    def test_unavailable_directory_rejected(self):
        with self.assertRaisesRegex(ValueError, "layout"):
            check_exact_layout(self.path / "absent", self.names)
