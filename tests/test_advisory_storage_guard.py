import sqlite3
import unittest

from nexus_exchange.advisory_storage_guard import require_ledger_table


class AdvisoryStorageGuardTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:', isolation_level=None)
        self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE main.advisory_attempts_v1(plan_id TEXT, payload TEXT, digest TEXT)')

    def test_normal_table_and_unrelated_trigger_are_allowed(self):
        self.db.execute('CREATE TABLE other(value TEXT)')
        self.db.execute('CREATE TRIGGER unrelated AFTER INSERT ON other BEGIN SELECT 1; END')
        require_ledger_table(self.db, reject_triggers=True)

    def test_missing_main_table_and_view_are_rejected(self):
        self.db.execute('DROP TABLE main.advisory_attempts_v1')
        with self.assertRaisesRegex(ValueError, 'schema missing'):
            require_ledger_table(self.db)
        self.db.execute('CREATE VIEW main.advisory_attempts_v1 AS SELECT 1')
        with self.assertRaisesRegex(ValueError, 'schema missing'):
            require_ledger_table(self.db)

    def test_temp_table_or_view_shadows_are_rejected_case_insensitively(self):
        for kind, suffix in (('TABLE', '(x TEXT)'), ('VIEW', 'AS SELECT 1')):
            with self.subTest(kind=kind):
                self.db.execute(f'CREATE TEMP {kind} ADVISORY_ATTEMPTS_V1 {suffix}')
                with self.assertRaisesRegex(ValueError, 'shadow'):
                    require_ledger_table(self.db)
                self.db.execute(f'DROP {kind} temp.ADVISORY_ATTEMPTS_V1')
        require_ledger_table(self.db)

    def test_main_and_temp_triggers_block_mutation_not_diagnostic_read(self):
        for prefix, schema in (('', 'main'), ('TEMP ', 'temp')):
            with self.subTest(schema=schema):
                self.db.execute(f'CREATE {prefix}TRIGGER unexpected AFTER INSERT ON main.advisory_attempts_v1 BEGIN SELECT 1; END')
                require_ledger_table(self.db)
                with self.assertRaisesRegex(ValueError, 'unexpected advisory ledger trigger'):
                    require_ledger_table(self.db, reject_triggers=True)
                self.db.execute(f'DROP TRIGGER {schema}.unexpected')
        require_ledger_table(self.db, reject_triggers=True)

    def test_guard_does_not_decode_schema_text_or_mutate_transaction(self):
        seen = []
        self.db.text_factory = lambda value: seen.append(value) or value.decode()
        self.db.execute('BEGIN IMMEDIATE')
        require_ledger_table(self.db, reject_triggers=True)
        self.assertTrue(self.db.in_transaction)
        self.assertEqual(seen, [])
        self.db.execute('ROLLBACK')
