import unittest
from decimal import localcontext
from nexus_exchange.corporate_plan_summary import (
    SavedPlanSummary, summarize_saved_plan, comparison_text,
)


def record():
    return dict(plan_id='a'*64, created_at='2026-01-02T03:04:05.000000+00:00',
        scenario=dict(currency='USD', compensation='100.00', delivery_days=3,
            probability_delivery_bps=8000, probability_payment_given_delivery_bps=7500,
            payment_days_after_delivery=30, labor_hours=10,
            costs=dict.fromkeys(('platform_fees', 'software', 'materials', 'subcontracting',
                                 'taxes', 'deposits', 'other'), '1.25')))


class PlanComparisonTests(unittest.TestCase):
    def test_exact_cost_sum_and_reference_count_are_not_authority(self):
        raw = record()
        with localcontext() as ctx:
            ctx.prec = 2
            row = summarize_saved_plan(raw, reference_coverage=(1, 17))
        self.assertEqual(row.assumed_cost_total, '8.75')
        self.assertEqual(row.unknown_financial_inputs, 0)
        text = comparison_text((row,))
        self.assertIn('USD 8.75 assumed costs', text)
        self.assertIn('1/17 assumptions have recorded references (unverified)', text)
        self.assertIn('No ranking', text)
        self.assertIn('ALL COMMERCIAL ACTIONS HELD', text)
        self.assertNotIn(raw['plan_id'], text)

    def test_unknown_costs_and_unavailable_references_are_not_zero(self):
        raw = record()
        raw['scenario']['costs']['software'] = None
        raw['scenario']['probability_delivery_bps'] = None
        row = summarize_saved_plan(raw)
        self.assertIsNone(row.assumed_cost_total)
        self.assertEqual(row.unknown_financial_inputs, 2)
        text = comparison_text((row,))
        self.assertIn('assumed cost total unknown', text)
        self.assertIn('2/13 financial inputs unknown', text)
        self.assertIn('reference coverage unavailable', text)
        self.assertNotIn('0/17', text)

    def test_maximum_cost_and_malformed_metadata(self):
        raw = record()
        raw['scenario']['costs'] = dict.fromkeys(raw['scenario']['costs'], '999999999999.99')
        row = summarize_saved_plan(raw, reference_coverage=(0, 17))
        self.assertEqual(row.assumed_cost_total, '6999999999999.93')
        for coverage in ((True, 17), (18, 17), (0, 0), [0, 17]):
            with self.subTest(coverage=coverage), self.assertRaises(ValueError):
                summarize_saved_plan(raw, reference_coverage=coverage)
        raw['scenario']['costs']['software'] = '1e3'
        with self.assertRaises(ValueError):
            summarize_saved_plan(raw)

    def test_legacy_summary_has_no_invented_cost_or_coverage(self):
        row = SavedPlanSummary('b'*64, record()['created_at'], '0.00', 0)
        text = comparison_text((row,))
        self.assertIn('financial input detail unavailable', text)
        self.assertIn('reference coverage unavailable', text)
        self.assertNotIn('USD 0.00 assumed costs', text)
