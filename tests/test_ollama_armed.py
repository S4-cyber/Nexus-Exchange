import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nexus_exchange import advisory_launch_marker as marker
from nexus_exchange.ollama_armed import prepare_armed_generate

TOKEN = 'a' * 64
OTHER = 'b' * 64


class ArmedGenerateTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'events.sqlite3'
        self.db = self.connect()
        marker.initialize(self.db)
        self.ticket = {'reservation_id': TOKEN, 'plan_id': 'c'*64,
                       'request_sha256': 'd'*64, 'attempt': 1}
        self.store, self.original, self.current, self.now = object(), object(), object(), object()
        patcher = patch('nexus_exchange.ollama_armed.prepare_reserved_generate',
                        return_value=({'request_sha256': 'd'*64}, b'body'))
        self.prepare = patcher.start()
        self.addCleanup(patcher.stop)

    def connect(self):
        db = sqlite3.connect(self.path, isolation_level=None)
        self.addCleanup(db.close)
        return db

    def call(self, **kwargs):
        options = dict(now=self.now, approved=True, halted=False)
        return prepare_armed_generate(self.db, self.store, self.ticket, self.original,
                                      self.current, 'qwen3:4b', 'e'*64, **dict(options, **kwargs))

    def test_exact_durable_marker_and_forwarding(self):
        marker.arm(self.db, TOKEN)
        self.db.close()
        self.db = self.connect()
        self.assertEqual(self.call(history_pin='old', current_history_pin='new'),
                         ({'request_sha256': 'd'*64}, b'body'))
        self.prepare.assert_called_once_with(self.store, self.ticket, self.original, self.current,
            'qwen3:4b', 'e'*64, now=self.now, approved=True, halted=False,
            history_pin='old', current_history_pin='new')
        marker.require_armed(self.db, TOKEN)
        self.assertFalse(self.db.in_transaction)

    def test_no_marker_or_foreign_reservation(self):
        with self.assertRaises(PermissionError):
            self.call()
        marker.arm(self.db, OTHER)
        with self.assertRaises(PermissionError):
            self.call()
        self.prepare.assert_not_called()
        marker.require_armed(self.db, OTHER)

    def test_consent_and_halt_before_reads(self):
        with patch.object(marker, 'require_armed') as check:
            for changes in ({'approved': None}, {'approved': 1}, {'halted': None}, {'halted': True}, {'halted': 0}):
                with self.subTest(changes=changes), self.assertRaises(PermissionError):
                    self.call(**changes)
            check.assert_not_called()
        self.prepare.assert_not_called()

    def test_changed_marker_after_prepare_withholds_bytes(self):
        marker.arm(self.db, TOKEN)
        def change(*args, **kwargs):
            other = self.connect()
            marker.clear(other, TOKEN)
            marker.arm(other, OTHER)
            return {}, b'body'
        self.prepare.side_effect = change
        with self.assertRaises(PermissionError):
            self.call()
        marker.require_armed(self.db, OTHER)

    def test_rejected_prepare_preserves_marker(self):
        marker.arm(self.db, TOKEN)
        self.prepare.side_effect = ValueError('stale scope')
        with self.assertRaisesRegex(ValueError, 'stale scope'):
            self.call()
        marker.require_armed(self.db, TOKEN)

    def test_missing_schema_unsafe_durability_and_corruption(self):
        marker.arm(self.db, TOKEN)
        self.db.execute('PRAGMA main.synchronous=OFF')
        with self.assertRaises(PermissionError):
            self.call()
        self.db.execute('PRAGMA main.synchronous=FULL')
        self.db.execute('UPDATE advisory_launch_v1 SET reservation_id=?', ('bad',))
        with self.assertRaises(ValueError):
            self.call()
        self.db.execute('DROP TABLE advisory_launch_v1')
        with self.assertRaises(ValueError):
            self.call()
        self.prepare.assert_not_called()
        self.assertFalse(self.db.in_transaction)

    def test_existing_transaction_and_temp_trigger_fail_closed(self):
        marker.arm(self.db, TOKEN)
        self.db.execute('BEGIN')
        with self.assertRaises(PermissionError):
            self.call()
        self.assertTrue(self.db.in_transaction)
        self.db.execute('ROLLBACK')
        self.db.execute('CREATE TEMP TRIGGER bad AFTER DELETE ON main.advisory_launch_v1 BEGIN SELECT 1; END')
        with self.assertRaises(ValueError):
            self.call()
        self.prepare.assert_not_called()
        self.assertFalse(self.db.in_transaction)

    def test_invalid_ticket_never_prepares(self):
        marker.arm(self.db, TOKEN)
        for ticket in (None, {}, {'reservation_id': True}, {'reservation_id': 'z'*64}):
            self.ticket = ticket
            with self.subTest(ticket=ticket), self.assertRaises(ValueError):
                self.call()
        self.prepare.assert_not_called()
        marker.require_armed(self.db, TOKEN)
