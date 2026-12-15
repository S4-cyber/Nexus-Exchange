"""Synthetic SQLite fault injection for declared preferences, never authority."""
import tempfile
import unittest
from pathlib import Path
from nexus_exchange.owner_profile import ProfileStore, ProfileChangedError, profile_revision


def profile(hours=20):
    return dict(mode="genesis", budget="0", hours_per_week=hours,
                sources=["sam"], naics=["541519"], cpv=[], keywords=["software"])


class ProfileWriteIntegrityTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "profile.sqlite3"
        self.store = ProfileStore(self.path)
        self.addCleanup(self.store.db.close)

    def test_ignored_insert_cannot_report_saved_revision(self):
        self.store.db.execute("""CREATE TRIGGER ignore_insert BEFORE INSERT ON owner_profile_v1
            BEGIN SELECT RAISE(IGNORE); END""")
        with self.assertRaises(ValueError):
            self.store.save(profile(), halted=False, expected_revision=None)
        self.assertIsNone(self.store.load(halted=False))
        self.assertFalse(self.store.db.in_transaction)

    def test_ignored_update_even_same_payload_is_not_a_successful_write(self):
        revision = self.store.save(profile(), halted=False)
        self.store.db.execute("""CREATE TRIGGER ignore_update BEFORE UPDATE ON owner_profile_v1
            BEGIN SELECT RAISE(IGNORE); END""")
        for hours in (20, 8):
            with self.subTest(hours=hours), self.assertRaises(ValueError):
                self.store.save(profile(hours), halted=False, expected_revision=revision)
        self.assertEqual(profile_revision(self.store.load(halted=False)), revision)

    def test_mutated_write_rolls_back(self):
        revision = self.store.save(profile(), halted=False)
        self.store.db.execute("""CREATE TRIGGER corrupt_update AFTER UPDATE ON owner_profile_v1
            BEGIN UPDATE owner_profile_v1 SET digest='bad' WHERE slot=1; END""")
        with self.assertRaises(ValueError):
            self.store.save(profile(8), halted=False, expected_revision=revision)
        self.assertEqual(profile_revision(self.store.load(halted=False)), revision)

    def test_ignored_delete_rolls_back(self):
        revision = self.store.save(profile(), halted=False)
        self.store.db.execute("""CREATE TRIGGER ignore_delete BEFORE DELETE ON owner_profile_v1
            BEGIN SELECT RAISE(IGNORE); END""")
        with self.assertRaises(ValueError):
            self.store.clear(halted=False, expected_revision=revision)
        self.assertEqual(profile_revision(self.store.load(halted=False)), revision)
        self.assertFalse(self.store.db.in_transaction)

    def test_temp_shadow_does_not_replace_main_preferences(self):
        revision = self.store.save(profile(), halted=False)
        self.store.db.execute("CREATE TEMP TABLE owner_profile_v1(slot INTEGER PRIMARY KEY, payload TEXT, digest TEXT)")
        self.assertEqual(profile_revision(self.store.load(halted=False)), revision)
        updated = self.store.save(profile(8), halted=False, expected_revision=revision)
        with ProfileStore.open_read_only(self.path) as reader:
            self.assertEqual(profile_revision(reader.load(halted=False)), updated)
        self.store.clear(halted=False, expected_revision=updated)
        self.assertIsNone(self.store.load(halted=False))

    def test_normal_clear_empty_and_stale_revision(self):
        self.store.clear(halted=False, expected_revision=None)
        revision = self.store.save(profile(), halted=False, expected_revision=None)
        with self.assertRaises(ProfileChangedError):
            self.store.clear(halted=False, expected_revision=None)
        self.store.clear(halted=False, expected_revision=revision)
        self.store.clear(halted=False)
        self.assertIsNone(self.store.load(halted=False))
