"""Exercise the real saved correspondence stores on the existing runtime path."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nexus_exchange.correspondence_thread import ThreadStore
from nexus_exchange.operator_drafts import DraftStore
from nexus_exchange.operator_history_read import open_history
from nexus_exchange.operator_recipients import RecipientStore, prepare_recipient
from nexus_exchange.operator_scenarios import OperatorScenario
from test_operator_drafts import NOW
from test_operator_recipients import draft, contact, REFERENCE


class OperatorHistoryReadIntegrationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.draft = draft()
        self.recipient = prepare_recipient(self.draft, contact(),
            organization_name='Synthetic supplier', evidence_reference=REFERENCE,
            now=NOW, halted=False)
        self.paths = tuple(self.directory / name for name in (
            'operator.sqlite3', 'operator-recipients.sqlite3', 'operator-threads.sqlite3'))
        with DraftStore(self.paths[0]) as store:
            self.saved = store.save(self.draft, now=NOW, halted=False)
        with RecipientStore(self.paths[1]) as store:
            self.declaration = store.save(self.draft, self.recipient,
                confirmed=True, now=NOW, halted=False)
        with ThreadStore(self.paths[2]) as store:
            self.thread = store.open(self.draft, self.recipient,
                confirmed=True, now=NOW, halted=False)

    def test_historical_runtime_reads_all_three_stores_read_only(self):
        before = [path.read_bytes() for path in self.paths]
        adapter = OperatorScenario(self.directory, halt_check=lambda: False, clock=lambda: NOW)
        plan_id = self.draft['request']['plan_id']
        draft_id = self.draft['draft_id']
        recipient_id = self.recipient['recipient_id']
        with patch('nexus_exchange.operator_history_read.open_history', wraps=open_history) as opened:
            self.assertEqual(adapter.history(plan_id, draft_id)['draft'], self.draft)
            self.assertEqual(adapter.history_list(plan_id)['rows'][0]['draft'], self.draft)
            rows = adapter.recipient_history(plan_id, draft_id)['rows']
            self.assertEqual(rows[0]['candidate'], self.recipient)
            self.assertEqual(adapter.thread_history(plan_id, draft_id, recipient_id), self.thread)
        self.assertEqual({call.kwargs['table'] for call in opened.call_args_list}, {
            'operator_drafts_v1', 'operator_recipients_v1', 'operator_threads_v1'})
        self.assertEqual([path.read_bytes() for path in self.paths], before)

    def test_read_only_stores_reject_mutation_even_for_idempotent_replay(self):
        before = [path.read_bytes() for path in self.paths]
        with DraftStore(self.paths[0], existing_only=True, read_only=True) as store:
            with self.assertRaises(PermissionError):
                store.save(self.draft, now=NOW, halted=False)
        with RecipientStore(self.paths[1], existing_only=True, read_only=True) as store:
            with self.assertRaises(PermissionError):
                store.save(self.draft, self.recipient, confirmed=True, now=NOW, halted=False)
        with ThreadStore(self.paths[2], existing_only=True, read_only=True) as store:
            with self.assertRaises(PermissionError):
                store.open(self.draft, self.recipient, confirmed=True, now=NOW, halted=False)
        self.assertEqual([path.read_bytes() for path in self.paths], before)

    def test_read_only_cannot_initialize_or_repair(self):
        for index, cls in enumerate((DraftStore, RecipientStore, ThreadStore)):
            missing = self.directory / f'missing-{index}.sqlite3'
            with self.subTest(store=cls.__name__):
                with self.assertRaises(ValueError):
                    cls(missing, existing_only=True, read_only=True)
                self.assertFalse(missing.exists())
                with self.assertRaises(ValueError):
                    cls(missing, read_only=True)
                self.assertFalse(missing.exists())
                db = sqlite3.connect(missing)
                db.execute('CREATE TABLE unrelated(value TEXT)')
                db.close()
                before = missing.read_bytes()
                with self.assertRaises(ValueError):
                    cls(missing, existing_only=True, read_only=True)
                self.assertEqual(missing.read_bytes(), before)

    def test_duplicate_thread_identity_is_not_silently_selected(self):
        db = sqlite3.connect(self.paths[2])
        try:
            db.executescript('ALTER TABLE operator_threads_v1 RENAME TO old_threads; '
                'CREATE TABLE operator_threads_v1 AS SELECT * FROM old_threads; '
                'INSERT INTO operator_threads_v1 SELECT * FROM old_threads; DROP TABLE old_threads;')
        finally:
            db.close()
        with ThreadStore(self.paths[2], existing_only=True, read_only=True) as store:
            with self.assertRaisesRegex(ValueError, 'duplicate'):
                store.get(self.draft, self.recipient, halted=False)
