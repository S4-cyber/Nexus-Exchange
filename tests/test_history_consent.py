from unittest import TestCase
from nexus_exchange import sam_registration_preflight as preflight
from nexus_exchange.sam_registration_scope import canonical_registration_scope

SECRET = b'k' * 32
UEI = 'ZZZZ12345678'
KEY = 'synthetic-key-123'
SCOPE = canonical_registration_scope(SECRET, UEI, KEY)


def row(seq=1, token='a'*32, completed=100, outcome='FAILED'):
    return (seq, token, 100, completed, outcome, SCOPE['task'], SCOPE['binding'], 100)


class HistoryConsentTests(TestCase):
    def binding(self, rows):
        return preflight.check_consent_scope_history(SECRET, UEI, KEY, rows)

    def test_stable_separate_domain(self):
        first = self.binding([])
        self.assertEqual(first, self.binding([]))
        self.assertEqual(first['task'], SCOPE['task'])
        self.assertNotEqual(first['binding'], SCOPE['binding'])
        self.assertRegex(first['binding'], r'\A[0-9a-f]{64}\Z')
        self.assertEqual(preflight.check_scope_history(SECRET, UEI, KEY, []), SCOPE)

    def test_retry_history_change_invalidates_scope(self):
        self.assertNotEqual(self.binding([]), self.binding([row()]))
        self.assertNotEqual(self.binding([row()]), self.binding([row(token='b'*32)]))
        self.assertNotEqual(self.binding([row()]), self.binding([row(completed=101)]))
        self.assertNotEqual(self.binding([row()]), self.binding([row(), row(2, 'b'*32)]))

    def test_existing_policy_still_denies(self):
        for rows in ([row(completed=None, outcome=None)], [row(outcome='INTERRUPTED')],
                     [row(), row(2), row(3)]):
            with self.subTest(rows=rows), self.assertRaises(PermissionError):
                self.binding(rows)
