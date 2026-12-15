import unittest
from dataclasses import FrozenInstanceError

from nexus_exchange.service_scenarios import evaluate_service_scenario


def scenario(**changes):
    return dict(source_id='erate', fee_cents=(20000, 30000),
                cost_cents=(12000, 18000), upfront_cash_cents=(0, 5000),
                available_cash_cents=5000, payment_days=(14, 30)) | changes


class ServiceScenarioTests(unittest.TestCase):
    def test_exact_conservative_bounds(self):
        result = evaluate_service_scenario(scenario())
        self.assertEqual(result.contribution_cents, (2000, 18000))
        self.assertEqual(result.cash_shortfall_cents, (0, 0))
        self.assertEqual(result.payment_days, (14, 30))
        self.assertEqual(result.economic_status, 'positive_range')
        self.assertEqual(result.cash_status, 'within_assumed_budget')

    def test_negative_and_uncertain_ranges(self):
        for fee, expected in [((0, 11999), 'negative_range'),
                              ((10000, 20000), 'nonpositive_possible'),
                              ((18000, 18000), 'nonpositive_possible')]:
            with self.subTest(fee=fee):
                self.assertEqual(evaluate_service_scenario(scenario(fee_cents=fee)).economic_status, expected)

    def test_unknown_is_not_zero(self):
        for field in ('fee_cents', 'cost_cents', 'upfront_cash_cents',
                      'available_cash_cents', 'payment_days'):
            with self.subTest(field=field):
                result = evaluate_service_scenario(scenario(**{field: None}))
                self.assertIn(field, result.unknown_inputs)
                self.assertFalse(result.execution_authority)
        result = evaluate_service_scenario(scenario(cost_cents=None, available_cash_cents=None))
        self.assertIsNone(result.contribution_cents)
        self.assertIsNone(result.cash_shortfall_cents)
        self.assertEqual(result.economic_status, 'unknown')
        self.assertEqual(result.cash_status, 'unknown')

    def test_zero_budget_is_not_zero_cost(self):
        result = evaluate_service_scenario(scenario(available_cash_cents=0))
        self.assertEqual(result.cash_shortfall_cents, (0, 5000))
        self.assertEqual(result.cash_status, 'shortfall_possible')
        result = evaluate_service_scenario(scenario(available_cash_cents=0, upfront_cash_cents=(1, 5000)))
        self.assertEqual(result.cash_status, 'shortfall_certain')
        result = evaluate_service_scenario(scenario(available_cash_cents=0, upfront_cash_cents=(0, 0)))
        self.assertEqual(result.cash_status, 'within_assumed_budget')
        self.assertEqual(result.contribution_cents, (2000, 18000))

    def test_exclude_recoveries_and_investments(self):
        for source in ('treasury_direct', 'sec_ng_dividends', 'ca_unclaimed', 'unknown', True):
            with self.subTest(source=source), self.assertRaises(ValueError):
                evaluate_service_scenario(scenario(source_id=source))
        for source in ('erate', 'cal_eprocure', 'ramp_la'):
            self.assertEqual(evaluate_service_scenario(scenario(source_id=source)).source_id, source)

    def test_strict_shape_and_ranges(self):
        bad = [scenario(fee_cents=(1, 0)), scenario(fee_cents=(-1, 1)),
               scenario(cost_cents=(True, 2)), scenario(upfront_cash_cents=(0, 1.0)),
               scenario(payment_days=(0, 3661)), scenario(available_cash_cents=True),
               scenario(fee_cents=(0, 10**12 + 1)), scenario(payment_days='14'),
               scenario(execution_authority=True), scenario(currency='EUR')]
        missing = scenario()
        missing.pop('cost_cents')
        for raw in bad + [missing, []]:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                evaluate_service_scenario(raw)

    def test_scenario_not_verified_opportunity_or_authority(self):
        raw = scenario(fee_cents=[20000, 30000])
        result = evaluate_service_scenario(raw)
        raw['fee_cents'][0] = 0
        self.assertEqual(result.contribution_cents, (2000, 18000))
        self.assertEqual(result.fee_cents, (20000, 30000))
        self.assertEqual(result.cost_cents, (12000, 18000))
        self.assertEqual(result.upfront_cash_cents, (0, 5000))
        self.assertEqual(result.available_cash_cents, 5000)
        self.assertIs(result.execution_authority, False)
        self.assertIs(result.demand_verified, False)
        self.assertIs(result.terms_verified, False)
        self.assertIs(result.eligibility_verified, False)
        with self.assertRaises(FrozenInstanceError):
            result.execution_authority = True
