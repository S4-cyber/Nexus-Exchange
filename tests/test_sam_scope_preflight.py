from datetime import datetime, timezone
from unittest import TestCase

from nexus_exchange.sam_registration_scope import canonical_registration_scope
from nexus_exchange.sam_registration_preflight import check_scope_history

SECRET = b'k' * 32
UEI = 'ZZZZ12345678'
KEY = 'synthetic-key-123'
SCOPE = canonical_registration_scope(SECRET, UEI, KEY)
NOW = int(datetime(2026, 12, 5, tzinfo=timezone.utc).timestamp())


def row(seq=1, task=None, binding=None, outcome='FAILED', completed=NOW, claimed=NOW):
    return (seq, 'a' * 32, NOW, completed, outcome,
            SCOPE['task'] if task is None else task,
            SCOPE['binding'] if binding is None else binding, claimed)


class ScopePreflightTests(TestCase):
    def test_empty_history(self):
        self.assertEqual(check_scope_history(SECRET, UEI, KEY, []), SCOPE)

    def test_matching_failed_history(self):
        self.assertEqual(check_scope_history(SECRET, UEI, KEY, [row()]), SCOPE)

    def test_unreconciled_history_any_position(self):
        for rows in ([row(task='b' * 32)], [row(binding='b' * 64)],
                     [row(), row(seq=2, task='b' * 32)]):
            with self.assertRaisesRegex(PermissionError, '^SAM_SCOPE_HISTORY_REVIEW_REQUIRED$'):
                check_scope_history(SECRET, UEI, KEY, rows)

    def test_credential_or_entity_change(self):
        for uei, key in ((UEI, KEY + '-new'), ('AAAA12345678', KEY)):
            with self.assertRaisesRegex(PermissionError, '^SAM_SCOPE_HISTORY_REVIEW_REQUIRED$'):
                check_scope_history(SECRET, uei, key, [row()])

    def test_open_terminal_and_exhausted(self):
        for rows in ([row(outcome=None, completed=None)], [row(outcome='INTERRUPTED')],
                     [row(outcome='REVIEW_REQUIRED')], [row(), row(seq=2), row(seq=3)]):
            with self.assertRaisesRegex(PermissionError, '^SAM_SCOPE_TASK_BLOCKED$'):
                check_scope_history(SECRET, UEI, KEY, rows)

    def test_invalid_input_redacted(self):
        with self.assertRaisesRegex(ValueError, '^SAM_BINDING_INVALID$'):
            check_scope_history(SECRET, UEI.lower(), KEY, [])
