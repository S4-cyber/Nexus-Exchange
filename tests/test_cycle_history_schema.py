"""Cycle reports remain bound to the persistent main SQLite schema."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from nexus_exchange.cycle_history import CycleHistory, latest, validate_archive


class CycleHistorySchemaTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)
        self.db = sqlite3.connect(self.path / 'events.db', isolation_level=None)
        self.addCleanup(self.db.close)
        self.history = CycleHistory(self.db)

    def publish(self, index):
        brief = dict(format='nexus-engagement-brief-v1',
                     finished='2026-11-25T08:00:00+00:00', status='Completed',
                     notes=[str(index)], shortlist=[], sources=[],
                     jobs=dict(produced=0, existing=0, held=0, full=False),
                     external_actions=0)
        return self.history.publish(self.path, brief, lambda: None)

    def shadow(self):
        self.db.execute('CREATE TEMP TABLE cycle_briefs (digest TEXT PRIMARY KEY, '
                        'finished TEXT NOT NULL, status TEXT NOT NULL, body BLOB NOT NULL)')

    def test_shadow_cannot_redirect_publication(self):
        first = self.publish(1)
        self.shadow()
        self.publish(2)
        self.assertEqual(self.db.execute('SELECT digest FROM main.cycle_briefs').fetchall(), [(first,)])
        self.assertEqual(self.db.execute('SELECT count(*) FROM temp.cycle_briefs').fetchone(), (0,))
        self.assertEqual(self.history.read(first)['notes'], ['1'])

    def test_shadow_cannot_hide_history_or_snapshot_validation(self):
        first = self.publish(1)
        self.publish(2)
        self.shadow()
        self.assertEqual(self.history.earlier(latest(self.path))[0][0], first)
        self.assertEqual(validate_archive(self.db), 1)
        self.assertEqual(self.history.read(first)['notes'], ['1'])

    def test_corrupt_main_record_not_hidden_by_empty_shadow(self):
        self.publish(1)
        self.publish(2)
        self.db.execute('UPDATE main.cycle_briefs SET body=?', (b'{}',))
        self.shadow()
        with self.assertRaises(ValueError):
            validate_archive(self.db)

    def test_constructor_creates_main_despite_attached_namesake(self):
        self.db.execute('DROP TABLE main.cycle_briefs')
        self.db.execute("ATTACH DATABASE ':memory:' AS other")
        self.db.execute('CREATE TABLE other.cycle_briefs (digest TEXT)')
        CycleHistory(self.db)
        self.assertEqual(self.db.execute("SELECT name FROM main.sqlite_master WHERE name='cycle_briefs'").fetchall(), [('cycle_briefs',)])
        self.assertEqual(self.db.execute('SELECT count(*) FROM other.cycle_briefs').fetchone(), (0,))


if __name__ == '__main__':
    unittest.main()
