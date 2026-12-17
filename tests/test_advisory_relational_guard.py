"""Owned SQLite fixtures: advisory ledger must not participate in foreign keys."""
import sqlite3
import unittest

from nexus_exchange.advisory_storage_guard import require_ledger_table


class AdvisoryRelationalGuardTests(unittest.TestCase):
    def connect(self, enabled):
        db = sqlite3.connect(':memory:', isolation_level=None)
        self.addCleanup(db.close)
        db.execute('PRAGMA foreign_keys=' + ('ON' if enabled else 'OFF'))
        return db

    def test_incoming_case_variant_reference_denied_even_when_disabled(self):
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                db = self.connect(enabled)
                db.execute('CREATE TABLE advisory_attempts_v1(plan_id TEXT PRIMARY KEY, payload TEXT UNIQUE, digest TEXT)')
                db.execute('CREATE TABLE dependent(value TEXT REFERENCES ADVISORY_ATTEMPTS_V1(payload) ON UPDATE CASCADE)')
                db.execute("INSERT INTO advisory_attempts_v1 VALUES ('plan','old','digest')")
                db.execute("INSERT INTO dependent VALUES ('old')")
                require_ledger_table(db)
                db.execute('BEGIN IMMEDIATE')
                with self.assertRaisesRegex(ValueError, 'foreign key'):
                    require_ledger_table(db, reject_triggers=True)
                self.assertTrue(db.in_transaction)
                db.execute('ROLLBACK')
                self.assertEqual(db.execute('SELECT value FROM dependent').fetchone(), ('old',))

    def test_outgoing_and_self_references_denied(self):
        for target in ('other', 'ADVISORY_ATTEMPTS_V1'):
            with self.subTest(target=target):
                db = self.connect(False)
                db.execute('CREATE TABLE other(plan_id TEXT PRIMARY KEY)')
                db.execute(f'CREATE TABLE advisory_attempts_v1(plan_id TEXT PRIMARY KEY, payload TEXT REFERENCES {target}(plan_id), digest TEXT)')
                require_ledger_table(db)
                with self.assertRaisesRegex(ValueError, 'foreign key'):
                    require_ledger_table(db, reject_triggers=True)

    def test_unrelated_relations_and_temp_names_are_not_ledger_relations(self):
        db = self.connect(True)
        db.execute('CREATE TABLE advisory_attempts_v1(plan_id TEXT PRIMARY KEY, payload TEXT, digest TEXT)')
        db.execute('CREATE TABLE parent(id TEXT PRIMARY KEY)')
        db.execute('CREATE TABLE child(id TEXT REFERENCES parent(id))')
        db.execute('CREATE TEMP TABLE unrelated(id TEXT REFERENCES advisory_attempts_v1(plan_id))')
        seen = []
        db.text_factory = lambda raw: seen.append(raw) or raw.decode()
        require_ledger_table(db, reject_triggers=True)
        self.assertEqual(seen, [])

    def test_recheck_detects_new_relation_inside_transaction(self):
        db = self.connect(True)
        db.execute('CREATE TABLE advisory_attempts_v1(plan_id TEXT PRIMARY KEY, payload TEXT, digest TEXT)')
        db.execute('BEGIN IMMEDIATE')
        require_ledger_table(db, reject_triggers=True)
        db.execute('CREATE TABLE dependent(id TEXT REFERENCES advisory_attempts_v1(plan_id))')
        with self.assertRaisesRegex(ValueError, 'foreign key'):
            require_ledger_table(db, reject_triggers=True)
        db.execute('ROLLBACK')
        require_ledger_table(db, reject_triggers=True)
