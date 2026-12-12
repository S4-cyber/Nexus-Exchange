import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nexus_exchange import advisory_launch_marker as marker
from nexus_exchange import ollama_armed as armed

TOKEN = 'a' * 64
OTHER = 'b' * 64
REQUEST = 'd' * 64
BODY = b'bounded synthetic body'


class DispatchClaimTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / 'events.sqlite3'
        self.db = self.connect()
        marker.initialize(self.db)
        self.ticket = dict(reservation_id=TOKEN, plan_id='c'*64,
                           request_sha256=REQUEST, attempt=1)
        substitute = patch.object(armed, 'prepare_reserved_generate',
                                  return_value=({'request_sha256': REQUEST}, BODY))
        self.prepare = substitute.start()
        self.addCleanup(substitute.stop)

    def connect(self):
        db = sqlite3.connect(self.path, isolation_level=None, timeout=.05)
        self.addCleanup(db.close)
        return db

    def call(self, **changes):
        options = dict(now=object(), approved=True, halted=False)
        return armed.claim_armed_generate(self.db, object(), self.ticket, object(),
            object(), 'qwen3:4b', 'e'*64, **dict(options, **changes))

    def setup_claims(self):
        armed.initialize_dispatch_claims(self.db)
        marker.arm(self.db, TOKEN)

    def test_claim_is_durable_across_reopen_and_rearm(self):
        self.setup_claims()
        self.assertEqual(self.call(), ({'request_sha256': REQUEST}, BODY))
        row = self.db.execute('SELECT * FROM main.advisory_dispatch_v1').fetchone()
        self.assertEqual(row, (TOKEN, REQUEST, hashlib.sha256(BODY).hexdigest()))
        marker.require_armed(self.db, TOKEN)
        self.db.close()
        self.db = self.connect()
        with self.assertRaises(PermissionError):
            self.call()
        marker.clear(self.db, TOKEN)
        marker.arm(self.db, TOKEN)
        with self.assertRaises(PermissionError):
            self.call()
        self.assertFalse(self.db.in_transaction)

    def test_missing_claim_table_fails_closed(self):
        marker.arm(self.db, TOKEN)
        with self.assertRaises(PermissionError):
            self.call()
        self.prepare.assert_not_called()
        marker.require_armed(self.db, TOKEN)

    def test_provisioning_never_replaces_existing_table(self):
        self.setup_claims()
        self.call()
        marker.clear(self.db, TOKEN)
        with self.assertRaises(PermissionError):
            armed.initialize_dispatch_claims(self.db)
        self.assertEqual(self.db.execute('SELECT count(*) FROM main.advisory_dispatch_v1').fetchone(), (1,))

    def test_failure_before_claim_does_not_burn_reservation(self):
        self.setup_claims()
        self.prepare.side_effect = ValueError('stale Council scope')
        with self.assertRaisesRegex(ValueError, 'stale Council scope'):
            self.call()
        self.assertEqual(self.db.execute('SELECT count(*) FROM main.advisory_dispatch_v1').fetchone(), (0,))
        self.prepare.side_effect = None
        self.assertEqual(self.call()[1], BODY)

    def test_competing_claim_during_preflight_returns_no_second_body(self):
        self.setup_claims()
        other = self.connect()
        def compete(*args, **kwargs):
            self.prepare.side_effect = None
            previous = self.db
            self.db = other
            try:
                self.assertEqual(self.call()[1], BODY)
            finally:
                self.db = previous
            return {'request_sha256': REQUEST}, BODY
        self.prepare.side_effect = compete
        with self.assertRaises(PermissionError):
            self.call()
        self.assertEqual(self.db.execute('SELECT count(*) FROM main.advisory_dispatch_v1').fetchone(), (1,))

    def test_temp_trigger_and_durability_off_reject(self):
        self.setup_claims()
        self.db.execute('CREATE TEMP TRIGGER bad AFTER INSERT ON main.advisory_dispatch_v1 BEGIN DELETE FROM advisory_dispatch_v1; END')
        with self.assertRaises(PermissionError):
            self.call()
        self.db.execute('DROP TRIGGER bad')
        self.db.execute('PRAGMA main.synchronous=OFF')
        with self.assertRaises(PermissionError):
            self.call()
        self.prepare.assert_not_called()

    def test_explicit_consent_and_halt(self):
        self.setup_claims()
        for changes in ({'approved': 1}, {'approved': None}, {'halted': True}, {'halted': 0}):
            with self.subTest(changes=changes), self.assertRaises(PermissionError):
                self.call(**changes)
        self.prepare.assert_not_called()

    def test_invalid_prepared_digest_and_body_rejected(self):
        self.setup_claims()
        for result in (({'request_sha256': OTHER}, BODY), ({'request_sha256': REQUEST}, b''),
                       ({'request_sha256': REQUEST}, b'x' * 98305)):
            self.prepare.return_value = result
            with self.assertRaises(ValueError):
                self.call()
        self.assertEqual(self.db.execute('SELECT count(*) FROM main.advisory_dispatch_v1').fetchone(), (0,))

    def test_memory_database_cannot_provision_durable_claims(self):
        db = sqlite3.connect(':memory:', isolation_level=None)
        self.addCleanup(db.close)
        marker.initialize(db)
        with self.assertRaises(PermissionError):
            armed.initialize_dispatch_claims(db)

    def test_wrong_marker_prevents_claim(self):
        self.setup_claims()
        marker.clear(self.db, TOKEN)
        marker.arm(self.db, OTHER)
        with self.assertRaises(PermissionError):
            self.call()
        self.prepare.assert_not_called()
