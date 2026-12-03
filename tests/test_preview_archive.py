import hashlib
import stat
import unittest
import warnings
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo

from nexus_exchange.preview_archive import verify_archive


NAMES = ('NexusExchange.exe', 'SHA256.txt', 'GENESIS.json', 'PREVIEW.json',
         'BUILD-INVENTORY.json', 'SOURCE-REVIEW.json')


class PreviewArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'preview.zip'

    def make_zip(self, names=NAMES):
        with ZipFile(self.path, 'w') as archive:
            for name in names:
                archive.writestr(name, b'owned fixture')
        return self.pin()

    def pin(self):
        return hashlib.sha256(self.path.read_bytes()).hexdigest()

    def test_valid_pinned_archive_is_read_only(self):
        pin = self.make_zip()
        before = self.path.read_bytes()
        result = verify_archive(self.path, expected_sha256=pin)
        self.assertEqual(result['archive_sha256'], pin)
        self.assertEqual(result['members'], sorted(NAMES))
        self.assertIs(result['release_eligible'], False)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_wrong_or_malformed_pin_rejected(self):
        self.make_zip()
        for pin in ('0' * 64, 'A' * 64, '', None, True):
            with self.subTest(pin=pin), self.assertRaises(ValueError):
                verify_archive(self.path, expected_sha256=pin)

    def test_extra_missing_nested_case_changed_and_duplicate_entries_rejected(self):
        for names in (NAMES + ('extra.dll',), NAMES[:-1],
                      NAMES[:-1] + ('../SOURCE-REVIEW.json',),
                      NAMES[:-1] + ('source-review.json',), NAMES + (NAMES[0],)):
            with self.subTest(names=names), warnings.catch_warnings():
                warnings.simplefilter('ignore', UserWarning)
                pin = self.make_zip(names)
                with self.assertRaises(ValueError):
                    verify_archive(self.path, expected_sha256=pin)

    def test_symlink_member_rejected(self):
        self.make_zip(NAMES[:-1])
        with ZipFile(self.path, 'a') as archive:
            info = ZipInfo(NAMES[-1])
            info.create_system = 3
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, b'elsewhere')
        with self.assertRaises(ValueError):
            verify_archive(self.path, expected_sha256=self.pin())

    def test_corrupt_archive_rejected_even_if_digest_matches(self):
        self.path.write_bytes(b'not a zip')
        with self.assertRaises(ValueError):
            verify_archive(self.path, expected_sha256=self.pin())

    def test_zero_byte_member_rejected(self):
        self.make_zip(NAMES[:-1])
        with ZipFile(self.path, 'a') as archive:
            archive.writestr(NAMES[-1], b'')
        with self.assertRaises(ValueError):
            verify_archive(self.path, expected_sha256=self.pin())

    def test_symlink_archive_rejected(self):
        pin = self.make_zip()
        link = self.path.with_name('link.zip')
        try:
            link.symlink_to(self.path)
        except OSError:
            self.skipTest('symlinks unavailable')
        with self.assertRaises(ValueError):
            verify_archive(link, expected_sha256=pin)
