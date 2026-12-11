"""Persistent journal reads and mutations must not resolve temporary namesakes."""
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest

from nexus_exchange.event_store import EventStore, read_projection


NOW = datetime(2026, 12, 11, tzinfo=timezone.utc)


def event(state, task_id="fixture"):
    return dict(task_id=task_id, target="offline", state=state,
                timestamp="2026-12-10T00:00:00Z")


class EventSchemaIsolationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "events.sqlite3"
        self.store = EventStore(self.path)
        self.addCleanup(self.store.close)
        self.db = self.store.db

    def shadow(self):
        self.db.execute("CREATE TEMP TABLE EVENTS (seq INTEGER PRIMARY KEY, payload TEXT NOT NULL)")

    def test_append_persists_despite_empty_temporary_namesake(self):
        self.shadow()
        self.store.append(event("queued"))
        self.assertEqual(self.db.execute("SELECT count(*) FROM main.events").fetchone()[0], 1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM temp.events").fetchone()[0], 0)
        reopened = EventStore(self.path)
        try:
            self.assertEqual(reopened.read(), (event("queued"),))
        finally:
            reopened.close()

    def test_projection_and_read_ignore_temporary_view(self):
        self.store.append(event("queued"))
        self.db.execute("CREATE TEMP VIEW events AS SELECT seq,payload FROM main.events WHERE 0")
        self.assertEqual(self.store.read(), (event("queued"),))
        self.assertEqual(read_projection(self.db)["tasks"][0].task_id, "fixture")

    def test_recovery_does_not_abandon_or_modify_wrong_history(self):
        self.store.append(event("queued"))
        self.shadow()
        other = json.dumps(event("queued", "unrelated"))
        self.db.execute("INSERT INTO temp.events(payload) VALUES (?)", (other,))
        self.assertEqual(self.store.recover_interrupted(now=NOW), 1)
        self.assertEqual(self.store.read()[-1]["task_id"], "fixture")
        self.assertEqual(self.store.read()[-1]["state"], "interrupted")
        self.assertEqual(self.db.execute("SELECT payload FROM temp.events").fetchall(), [(other,)])
        self.assertEqual(self.store.recover_interrupted(now=NOW), 0)

    def test_corrupt_persistent_history_is_not_hidden_by_shadow(self):
        self.db.execute("INSERT INTO main.events(payload) VALUES ('invalid JSON')")
        self.shadow()
        for operation in (self.store.read, lambda: read_projection(self.db),
                          lambda: self.store.append(event("queued")),
                          lambda: self.store.recover_interrupted(now=NOW)):
            with self.subTest(operation=operation), self.assertRaises(ValueError):
                operation()
            self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.db.execute("SELECT count(*) FROM main.events").fetchone()[0], 1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM temp.events").fetchone()[0], 0)

    def test_attached_namesake_remains_unmodified(self):
        self.db.execute("ATTACH DATABASE ':memory:' AS auxiliary")
        self.db.execute("CREATE TABLE auxiliary.events (seq INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
        self.store.append(event("queued"))
        self.assertEqual(self.store.read(), (event("queued"),))
        self.assertEqual(self.db.execute("SELECT count(*) FROM auxiliary.events").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
