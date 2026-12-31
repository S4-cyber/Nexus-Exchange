"""Check the portable operator prompts with disposable app data only."""
import io
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools.windows_review import recovery


PRIVATE_TEXT = "fixture-owner-note-4f91"


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory(prefix="Nexus offline & test ")
        self.addCleanup(work.cleanup)
        self.package = Path(work.name).resolve()
        self.backup = self.package / "private backup"
        self.restored = self.package / "rehearsal"
        (self.package / "REVISIONS.txt").write_text(
            "Nexus-Operative   " + "a"*40 + "\nNexus-Exchange   " + "b"*40 + "\n", encoding="ascii")
        self.data = self.package / "Review data" / recovery.DATA_FOLDER
        recovery.seed_fixture(self.data)
        (self.data / "owner-note.txt").write_text(PRIVATE_TEXT)

    def prompts(self, *answers):
        stream = io.StringIO()
        with patch("builtins.input", side_effect=answers), redirect_stdout(stream):
            result = recovery.interactive(self.package)
        text = stream.getvalue()
        self.assertNotIn(PRIVATE_TEXT, text)
        return result, text

    def test_full_portable_roundtrip(self):
        original = {p.name: p.read_bytes() for p in self.data.iterdir() if p.is_file()}
        pin, text = self.prompts("1", str(self.backup), "CLOSED")
        self.assertRegex(pin, "^[a-f0-9]{64}$")
        self.assertIn(pin, text)
        self.assertEqual(self.prompts("2", str(self.backup), pin)[0], pin)
        self.assertEqual(self.prompts("3", str(self.backup), pin, str(self.restored), "CLOSED")[0], pin)
        self.assertEqual(self.prompts("4", str(self.backup), pin, str(self.restored), "CLOSED")[0], pin)
        self.assertEqual({p.name: p.read_bytes() for p in self.data.iterdir() if p.is_file()}, original)
        note = self.restored / "owner-note.txt"
        if recovery.APP == "Operative":
            self.assertEqual(note.read_text(), PRIVATE_TEXT)
        else:
            self.assertFalse(note.exists())
        recovery.check_fixture(self.restored)

    def test_bad_selection_or_missing_confirmation_never_writes(self):
        for selection in ("", "BACKUP", "5"):
            with self.assertRaises(ValueError):
                self.prompts(selection)
        for confirmation in ("", "yes", "closed"):
            with self.assertRaises(ValueError):
                self.prompts("1", str(self.backup), confirmation)
        for target in (".", "backup", "../backup", "", str(self.data)):
            with self.assertRaises(ValueError):
                self.prompts("1", target, "CLOSED")
        self.assertFalse(self.backup.exists())

    def test_restore_rejects_wrong_pin_and_existing_directory(self):
        pin, _ = self.prompts("1", str(self.backup), "CLOSED")
        for other in (pin.upper(), pin[:-1], "0"*64, ""):
            with self.assertRaises(ValueError):
                self.prompts("3", str(self.backup), other, str(self.restored), "CLOSED")
        self.assertFalse(self.restored.exists())
        self.restored.mkdir()
        protected = self.restored / "private.txt"
        protected.write_text(PRIVATE_TEXT)
        with self.assertRaises(ValueError):
            self.prompts("3", str(self.backup), pin, str(self.restored), "CLOSED")
        self.assertEqual(protected.read_text(), PRIVATE_TEXT)

    def test_isolated_runtime_can_execute_the_rehearsal_from_another_folder(self):
        result = subprocess.run([sys.executable, "-I", "-B", recovery.__file__, "--check"],
                                cwd=self.package, timeout=60, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Recovery rehearsal passed", result.stdout)
        self.assertNotIn(str(self.package), result.stdout)
        self.assertFalse(self.backup.exists())

    def test_missing_or_ambiguous_version_cannot_downgrade_a_backup(self):
        revisions = self.package / "REVISIONS.txt"
        revisions.write_bytes(revisions.read_bytes()*2)
        with self.assertRaises(ValueError):
            self.prompts("1", str(self.backup), "CLOSED")
        self.assertFalse(self.backup.exists())
        revisions.unlink()
        with self.assertRaises(FileNotFoundError):
            self.prompts("1", str(self.backup), "CLOSED")
        self.assertFalse(self.backup.exists())
