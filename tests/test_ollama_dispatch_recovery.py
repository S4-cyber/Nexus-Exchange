import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nexus_exchange import advisory_launch_marker as marker
from nexus_exchange import ollama_armed as armed

TOKEN = 'a' * 64
REQUEST = 'b' * 64
BODY = 'c' * 64
OTHER = 'd' * 64


class DispatchRecoveryTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / 'events.sqlite3'
        self.db = self.connect()
        marker.initialize(self.db)
        armed.initialize_dispatch_claims(self.db)
        marker.arm(self.db, TOKEN)
        self.ticket = dict(reservation_id=TOKEN, plan_id=OTHER,
                           request_sha256=REQUEST, attempt=1)

    def connect(self):
        db = sqlite3.connect(self.path, isolation_level=None, timeout=.05)
        self.addCleanup(db.close)
        return db

    def insert(self, reservation=TOKEN, request=REQUEST, body=BODY):
        self.db.execute('INSERT INTO main.advisory_dispatch_v1 VALUES (?,?,?)',
                        (reservation, request, body))

    def inspect(self, ticket=None):
        return armed.inspect_armed_dispatch(self.db, self.ticket if ticket is None else ticket)

    def assert_no_authority(self, result):
        self.assertIs(result['dispatch_permitted'], False)
        self.assertIs(result['worker_drained'], False)
        self.assertIs(result['external_authority'], False)
        self.assertIs(result['requires_reconciliation'], True)

    def test_no_receipt_is_not_authority(self):
        self.db.execute('PRAGMA query_only=ON')
        before = self.db.total_changes
        result = self.inspect()
        self.assertEqual(result['state'], 'NO_CLAIM_RECORDED')
        self.assertIsNone(result['body_sha256'])
        self.assert_no_authority(result)
        self.assertEqual(self.db.total_changes, before)
        self.assertFalse(self.db.in_transaction)

    def test_actual_claim_reopens_read_only(self):
        raw = b'synthetic offline request'
        with patch.object(armed, 'prepare_reserved_generate', return_value=(
                {'request_sha256': REQUEST}, raw)):
            armed.claim_armed_generate(self.db, object(), self.ticket, object(), object(),
                'qwen3:4b', OTHER, now=object(), approved=True, halted=False)
        self.db.close()
        self.db = self.connect()
        self.db.execute('PRAGMA query_only=ON')
        result = self.inspect()
        self.assertEqual(result['state'], 'CLAIM_RECORDED')
        self.assertEqual(result['request_sha256'], REQUEST)
        self.assertEqual(result['body_sha256'], hashlib.sha256(raw).hexdigest())
        self.assert_no_authority(result)
        marker.require_armed(self.db, TOKEN)

    def test_mismatched_request_pin_rejects(self):
        self.insert(request=OTHER)
        with self.assertRaises(PermissionError):
            self.inspect()
        self.assertFalse(self.db.in_transaction)

    def test_malformed_receipt_digests_reject(self):
        for bad in (b'x'*64, 'x'*64, 'a'*65, 'a'*100000):
            with self.subTest(bad_type=type(bad), length=len(bad)):
                self.db.execute('DELETE FROM main.advisory_dispatch_v1')
                self.insert(body=bad)
                with self.assertRaises(PermissionError):
                    self.inspect()
        self.assertFalse(self.db.in_transaction)

    def test_blob_alias_never_allows_reclaim(self):
        self.insert(reservation=TOKEN.encode('ascii'))
        with patch.object(armed, 'prepare_reserved_generate', return_value=(
                {'request_sha256': REQUEST}, b'synthetic')) as prepare:
            with self.assertRaises(PermissionError):
                armed.claim_armed_generate(self.db, object(), self.ticket, object(), object(),
                    'qwen3:4b', OTHER, now=object(), approved=True, halted=False)
            prepare.assert_not_called()
        with self.assertRaises(PermissionError):
            self.inspect()
        self.assertEqual(self.db.execute('SELECT count(*) FROM main.advisory_dispatch_v1').fetchone(), (1,))

    def test_text_and_blob_duplicate_reject(self):
        self.insert()
        self.insert(reservation=TOKEN.encode('ascii'))
        with self.assertRaises(PermissionError):
            self.inspect()

    def test_wrong_or_missing_marker_rejects(self):
        self.insert()
        marker.clear(self.db, TOKEN)
        with self.assertRaises(PermissionError):
            self.inspect()
        marker.arm(self.db, OTHER)
        with self.assertRaises(PermissionError):
            self.inspect()

    def test_missing_schema_unsafe_durability_and_temp_trigger(self):
        self.db.execute('PRAGMA synchronous=OFF')
        with self.assertRaises(PermissionError):
            self.inspect()
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('CREATE TEMP TRIGGER bad AFTER INSERT ON main.advisory_dispatch_v1 BEGIN SELECT 1; END')
        with self.assertRaises(PermissionError):
            self.inspect()
        self.db.execute('DROP TRIGGER bad')
        self.db.execute('DROP TABLE main.advisory_dispatch_v1')
        with self.assertRaises(PermissionError):
            self.inspect()
        self.assertFalse(self.db.in_transaction)

    def test_outer_transaction_is_not_rolled_back(self):
        self.db.execute('BEGIN')
        try:
            with self.assertRaises(PermissionError):
                self.inspect()
            self.assertTrue(self.db.in_transaction)
        finally:
            self.db.execute('ROLLBACK')

    def test_invalid_ticket_rejected(self):
        for change in ({'attempt': True}, {'attempt': 4}, {'plan_id': 'bad'},
                       {'request_sha256': None}, {'extra': True}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.inspect(dict(self.ticket, **change))
