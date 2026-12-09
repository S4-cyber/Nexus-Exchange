import sqlite3
import tempfile
import unittest
from pathlib import Path

from nexus_exchange import advisory_launch_marker as marker
from nexus_exchange.ollama_armed import initialize_dispatch_claims
from nexus_exchange.ollama_worker_admission import initialize_worker_bindings
from nexus_exchange.ollama_binding_recovery import inspect_worker_binding


class BindingRecoveryTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.db = sqlite3.connect(Path(root.name) / 'marker.sqlite', isolation_level=None)
        self.addCleanup(self.db.close)
        marker.initialize(self.db)
        initialize_dispatch_claims(self.db)
        initialize_worker_bindings(self.db)
        self.ticket = dict(reservation_id='a'*64, request_sha256='b'*64,
                           plan_id='c'*64, attempt=1)
        self.receipt = ('a'*64, 'b'*64, 'd'*64)
        marker.arm(self.db, self.receipt[0])

    def dispatch(self):
        self.db.execute('INSERT INTO main.advisory_dispatch_v1 VALUES (?,?,?)', self.receipt)

    def binding(self, receipt=None):
        self.db.execute('INSERT INTO main.advisory_worker_binding_v1 VALUES (?,?,?)',
                        self.receipt if receipt is None else receipt)

    def inspect(self, **changes):
        return inspect_worker_binding(self.db, self.ticket, **({'halted': True} | changes))

    def test_three_states_read_only(self):
        for state, setup in [('NO_DISPATCH', lambda: None),
                             ('DISPATCH_ONLY', self.dispatch), ('BINDING_RECORDED', self.binding)]:
            setup()
            self.db.execute('PRAGMA query_only=ON')
            before = self.db.total_changes
            result = self.inspect()
            self.assertEqual(result['state'], state)
            self.assertEqual(result['body_sha256'], None if state == 'NO_DISPATCH' else self.receipt[2])
            for flag in ('dispatch_permitted', 'worker_drained', 'clear_permitted',
                         'retry_permitted', 'external_authority'):
                self.assertIs(result[flag], False)
            self.assertIs(result['requires_reconciliation'], True)
            self.assertEqual(self.db.total_changes, before)
            self.assertFalse(self.db.in_transaction)
            self.db.execute('PRAGMA query_only=OFF')

    def test_orphan_binding_denied(self):
        self.binding()
        with self.assertRaises(PermissionError):
            self.inspect()

    def test_mismatched_binding_denied(self):
        self.dispatch()
        self.binding((self.receipt[0], self.receipt[1], 'e'*64))
        with self.assertRaises(PermissionError):
            self.inspect()

    def test_corruption_and_duplicate_alias_denied(self):
        self.dispatch()
        for receipt in [(b'a'*64, 'b'*64, 'd'*64), ('a'*64, 'b'*64, 'd'*100000),
                        ('a'*64, 'b'*64, b'd'*64), ('a'*64, 'b'*64, 'z'*64)]:
            with self.subTest(kind=type(receipt[2]), length=len(receipt[2])):
                self.binding(receipt)
                with self.assertRaises(PermissionError):
                    self.inspect()
                self.db.execute('DELETE FROM main.advisory_worker_binding_v1')
        self.binding()
        self.binding((b'a'*64, 'b'*64, 'd'*64))
        with self.assertRaises(PermissionError):
            self.inspect()

    def test_halt_and_marker_required(self):
        for halted in (False, None, 1):
            with self.assertRaises(PermissionError):
                self.inspect(halted=halted)
        marker.clear(self.db, self.receipt[0])
        with self.assertRaises(PermissionError):
            self.inspect()

    def test_missing_schema_not_repaired(self):
        self.db.execute('DROP TABLE main.advisory_worker_binding_v1')
        with self.assertRaises(PermissionError):
            self.inspect()
        self.assertIsNone(self.db.execute("SELECT 1 FROM main.sqlite_master WHERE name='advisory_worker_binding_v1'").fetchone())
        self.assertFalse(self.db.in_transaction)

    def test_outer_transaction_preserved(self):
        self.db.execute('BEGIN')
        try:
            with self.assertRaises(PermissionError):
                self.inspect()
            self.assertTrue(self.db.in_transaction)
        finally:
            self.db.execute('ROLLBACK')

    def test_trigger_and_durability_denied(self):
        self.db.execute('CREATE TEMP TRIGGER bad AFTER INSERT ON main.advisory_worker_binding_v1 BEGIN SELECT 1; END')
        with self.assertRaises(PermissionError):
            self.inspect()
        self.db.execute('DROP TRIGGER bad')
        self.db.execute('PRAGMA main.synchronous=OFF')
        with self.assertRaises(PermissionError):
            self.inspect()
        self.assertFalse(self.db.in_transaction)
