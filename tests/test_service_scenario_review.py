import unittest
from dataclasses import FrozenInstanceError, replace

from nexus_exchange.service_scenario_review import bind_reference, inspect_review, REVIEW_FIELDS


def scenario(**changes):
    return dict(source_id='erate', fee_cents=[20000, 30000],
                cost_cents=[12000, 18000], upfront_cash_cents=[0, 5000],
                available_cash_cents=5000, payment_days=[14, 30]) | changes


def ref(char):
    return 'sha256:' + char * 64 + ';bytes:42'


class ServiceScenarioReviewTests(unittest.TestCase):
    def bind(self, field, raw=None, artifact=None, opportunity=None):
        return bind_reference(scenario() if raw is None else raw,
                              opportunity_ref=opportunity or ref('a'),
                              field=field, reference=artifact or ref('b'), halted=False)

    def review(self, bindings=(), raw=None, opportunity=None):
        return inspect_review(scenario() if raw is None else raw,
                              opportunity_ref=opportunity or ref('a'),
                              bindings=bindings, halted=False)

    def test_complete_reference_coverage_never_approval(self):
        result = self.review([self.bind(f) for f in REVIEW_FIELDS])
        self.assertEqual(result.missing_fields, ())
        self.assertEqual(result.unknown_fields, ())
        self.assertEqual(result.referenced_fields, REVIEW_FIELDS)
        self.assertEqual(result.scenario.contribution_cents, (2000, 18000))
        self.assertFalse(result.independently_verified)
        self.assertFalse(result.execution_authority)
        self.assertIn('INDEPENDENT_REVIEW_REQUIRED', result.reasons)
        with self.assertRaises(FrozenInstanceError):
            result.execution_authority = True

    def test_unknown_and_missing_are_separate(self):
        result = self.review(raw=scenario(cost_cents=None), bindings=())
        self.assertEqual(result.unknown_fields, ('cost_cents',))
        self.assertNotIn('cost_cents', result.missing_fields)
        self.assertIn('demand', result.missing_fields)
        self.assertIn('ASSUMPTION_UNKNOWN:cost_cents', result.reasons)
        self.assertIn('REFERENCE_REQUIRED:demand', result.reasons)
        with self.assertRaises(ValueError):
            self.bind('cost_cents', raw=scenario(cost_cents=None))

    def test_scope_rejects_changed_value_source_and_opportunity(self):
        binding = self.bind('fee_cents')
        for raw in (scenario(fee_cents=[1, 2]), scenario(source_id='ramp_la'),
                    scenario(cost_cents=[1, 2])):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.review([binding], raw=raw)
        with self.assertRaises(ValueError):
            self.review([binding], opportunity=ref('c'))

    def test_canonical_and_order_independent(self):
        first = self.bind('fee_cents')
        second = self.bind('demand', artifact=ref('c'))
        self.assertEqual(self.review([first, second]), self.review([second, first],
            raw=scenario(fee_cents=(20000, 30000))))

    def test_duplicate_cap_and_invalid_binding(self):
        first = self.bind('demand')
        for bindings in ([first, first], [self.bind('demand', artifact=ref(c)) for c in 'bcde'],
                         [replace(first, field='unknown')], [replace(first, reference='fake')],
                         [replace(first, scope_sha256='0' * 64)], [dict(field='demand')],
                         [first] * 25):
            with self.subTest(bindings=bindings), self.assertRaises(ValueError):
                self.review(bindings)

    def test_invalid_source_and_references(self):
        for bad in ('', 'https://example.invalid', ref('A'), 'sha256:'+'a'*64+';bytes:0'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.bind('demand', artifact=bad or 'invalid')
        with self.assertRaises(ValueError):
            self.review(raw=scenario(source_id='treasury_direct'))
        with self.assertRaises(ValueError):
            self.review(opportunity='fake')

    def test_default_deny_and_financial_reasons(self):
        for halted in (None, True, 0):
            with self.subTest(halted=halted), self.assertRaises(PermissionError):
                inspect_review(scenario(), opportunity_ref=ref('a'), bindings=(), halted=halted)
            with self.assertRaises(PermissionError):
                bind_reference(scenario(), opportunity_ref=ref('a'), field='demand',
                               reference=ref('b'), halted=halted)
        result = self.review(raw=scenario(fee_cents=[0, 100], available_cash_cents=0))
        self.assertIn('FINANCIAL:negative_range', result.reasons)
        self.assertIn('CASH:shortfall_possible', result.reasons)
