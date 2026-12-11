import os
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from nexus_exchange.licensing_evidence import read_local, require_digest


class EvidenceReadTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'selected.bin'
        self.path.write_bytes(b'owned-fixture')

    def test_exact_bytes(self):
        self.assertEqual(read_local(self.path, 13), b'owned-fixture')

    def test_recheck_accepts_only_reviewed_bytes(self):
        pin = sha256(b'owned-fixture').hexdigest()
        self.assertIsNone(require_digest(self.path, 13, pin))
        self.path.write_bytes(b'other-fixture')
        with self.assertRaises(ValueError):
            require_digest(self.path, 13, pin)

    def test_invalid_review_pin_rejected_before_read(self):
        with patch('nexus_exchange.licensing_evidence.read_local') as read:
            for pin in (None, True, 'x' * 64, 'a' * 63):
                with self.subTest(pin=pin), self.assertRaises(ValueError):
                    require_digest(self.path, 13, pin)
            read.assert_not_called()

    def test_empty_and_oversize(self):
        with self.assertRaises(ValueError):
            read_local(self.path, 12)
        self.path.write_bytes(b'')
        with self.assertRaises(ValueError):
            read_local(self.path, 13)

    def test_bad_limits(self):
        for limit in (True, 0, -1, 8 * 1024 * 1024 + 1, 1.5):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                read_local(self.path, limit)

    def test_directory_rejected(self):
        with self.assertRaises(ValueError):
            read_local(self.path.parent, 4096)

    def test_relative_path_rejected(self):
        with self.assertRaises(ValueError):
            read_local(Path('relative.bin'), 4096)

    def test_symlink_rejected(self):
        link = self.path.with_name('link.bin')
        try:
            link.symlink_to(self.path)
        except (OSError, NotImplementedError):
            self.skipTest('Symlink creation unavailable')
        with self.assertRaises(ValueError):
            read_local(link, 4096)

    def test_hardlink_rejected(self):
        link = self.path.with_name('hard.bin')
        try:
            os.link(self.path, link)
        except (OSError, NotImplementedError):
            self.skipTest('Hardlink creation unavailable')
        with self.assertRaises(ValueError):
            read_local(link, 4096)

    def test_replacement_during_read(self):
        replacement = self.path.with_name('new.bin')
        replacement.write_bytes(b'other-fixture')
        original_read = os.read
        changed = False

        def replace_once(fd, count):
            nonlocal changed
            data = original_read(fd, count)
            if data and not changed:
                changed = True
                os.replace(replacement, self.path)
            return data

        with patch('nexus_exchange.licensing_evidence.os.read', side_effect=replace_once):
            with self.assertRaises((ValueError, OSError)):
                read_local(self.path, 4096)
        self.assertTrue(changed)

    def test_same_size_rewrite_is_not_masked_by_timestamps(self):
        # Inject a rewrite after bytes have been returned. Simulate stale/coarse
        # timestamps to exercise the independent byte comparison, not just stat.
        original_read = os.read
        changed = False

        def rewrite_once(fd, count):
            nonlocal changed
            data = original_read(fd, count)
            if data and not changed:
                changed = True
                self.path.write_bytes(b'other-fixture')
            return data

        with patch('nexus_exchange.licensing_evidence.os.read', side_effect=rewrite_once), \
                patch('nexus_exchange.licensing_evidence._stamp', return_value=(0,)):
            with self.assertRaises((ValueError, OSError)):
                read_local(self.path, 4096)
        self.assertTrue(changed)


if __name__ == '__main__':
    unittest.main()
