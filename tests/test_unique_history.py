import sqlite3
import unittest
from nexus_exchange.operator_history_read import unique_history_row


class UniqueHistoryRowTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE history (identity TEXT, value TEXT)')

    def lookup(self):
        return unique_history_row(self.db.execute(
            'SELECT value FROM history WHERE identity=? LIMIT 2', ('selected',)))

    def test_missing_and_single_identity(self):
        self.db.execute('INSERT INTO history VALUES (?,?)', ('other', 'ignored'))
        self.assertIsNone(self.lookup())
        self.db.execute('INSERT INTO history VALUES (?,?)', ('selected', 'retained'))
        self.assertEqual(self.lookup(), ('retained',))

    def test_identical_duplicate_rejected(self):
        self.db.executemany('INSERT INTO history VALUES (?,?)', [('selected', 'retained')]*2)
        with self.assertRaisesRegex(ValueError, 'ambiguous'):
            self.lookup()

    def test_conflicting_duplicate_rejected(self):
        self.db.executemany('INSERT INTO history VALUES (?,?)',
                            [('selected', 'retained'), ('selected', 'conflicting')])
        with self.assertRaisesRegex(ValueError, 'ambiguous'):
            self.lookup()

    def test_cursor_fetch_is_bounded(self):
        class Cursor:
            def fetchmany(self, size):
                if size != 2:
                    raise AssertionError('unexpected read budget')
                return [('one',), ('two',)]
        with self.assertRaisesRegex(ValueError, 'ambiguous'):
            unique_history_row(Cursor())
