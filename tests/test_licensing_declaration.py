import unittest
from copy import deepcopy
from nexus_exchange.licensing_declaration import build_declaration, validate_declaration

PIN = 'a' * 64
OBSERVED = '2026-12-04T00:00:00+00:00'
NOW = '2026-12-04T01:00:00+00:00'
REQ = dict(category='government', jurisdiction='us', qualification='sam-registration')
INPUT = dict(requirements=[REQ], source='https://example.invalid/rules')


class DeclarationTests(unittest.TestCase):
    def test_declaration_is_pending_evidence_not_authority(self):
        value = build_declaration(INPUT, PIN, OBSERVED, NOW, 'b'*64)
        self.assertEqual(value['requirements'], [REQ])
        self.assertEqual(value['observation_sha256'], PIN)
        self.assertEqual(value['evidence_sha256'], 'b'*64)
        self.assertEqual(value['declared_at'], NOW)
        validate_declaration(value, PIN, OBSERVED)
        self.assertNotIn('authority', value)
        value['requirements'][0]['qualification'] = 'changed'
        self.assertEqual(INPUT['requirements'], [REQ])

    def test_no_requirement_or_duplicate_claims_rejected(self):
        for reqs in ([], None, [REQ, REQ], [REQ]*13, [dict(REQ, extra=True)], [dict(REQ, jurisdiction='US')]):
            with self.subTest(reqs=reqs), self.assertRaises(ValueError):
                build_declaration(dict(INPUT, requirements=reqs), PIN, OBSERVED, NOW, 'b'*64)

    def test_unsafe_sources_rejected(self):
        for source in ('http://example.invalid/', 'https://user:pw@example.invalid/',
                       'https://example.invalid:80/', 'https://example.invalid/a b',
                       'https://example.invalid/\\x', 'https://example.invalid/?token=x',
                       'https://example.invalid/#fragment'):
            with self.subTest(source=source), self.assertRaises(ValueError):
                build_declaration(dict(INPUT, source=source), PIN, OBSERVED, NOW, 'b'*64)

    def test_wrong_observation_and_time_rejected(self):
        value = build_declaration(INPUT, PIN, OBSERVED, NOW, 'b'*64)
        for pin, observed in (('c'*64, OBSERVED), (PIN, '2026-12-05T00:00:00+00:00')):
            with self.assertRaises(ValueError):
                validate_declaration(value, pin, observed)
        for now in ('2026-12-03T00:00:00+00:00', '2026-12-04T01:00:00', 'bad'):
            with self.assertRaises(ValueError):
                build_declaration(INPUT, PIN, OBSERVED, now, 'b'*64)

    def test_import_cannot_claim_status_or_supply_pins(self):
        for field in ('external_authority', 'observation_sha256', 'evidence_sha256', 'declared_at', 'state'):
            with self.assertRaises(ValueError):
                build_declaration(dict(INPUT, **{field: True}), PIN, OBSERVED, NOW, 'b'*64)
        value = build_declaration(INPUT, PIN, OBSERVED, NOW, 'b'*64)
        for bad in (dict(value, external_authority=True), dict(value, evidence_sha256='invalid')):
            with self.assertRaises(ValueError):
                validate_declaration(bad, PIN, OBSERVED)


if __name__ == '__main__':
    unittest.main()
