import unittest
from nexus_exchange.corporate_plan_summary import SavedPlanSummary, summarize_saved_plan, plan_choices


class CorporatePlanSummaryTests(unittest.TestCase):
    def setUp(self):
        self.record = dict(plan_id='a'*64, created_at='2026-01-02T03:04:05.000000+00:00',
                           scenario=dict(currency='USD', compensation='100.00', delivery_days=3,
                               probability_delivery_bps=8000, probability_payment_given_delivery_bps=7500,
                               payment_days_after_delivery=30, labor_hours=10,
                               costs=dict.fromkeys(('platform_fees', 'software', 'materials',
                                   'subcontracting', 'taxes', 'deposits', 'other'), '0.00')))

    def test_projection_discloses_assumptions_and_omits_other_fields(self):
        value = summarize_saved_plan(dict(self.record, private_note='not displayed'))
        self.assertEqual(value, SavedPlanSummary('a'*64, self.record['created_at'], '100.00', 3, '0.00', 0))
        ids, labels = plan_choices((value,))
        self.assertEqual(ids, ('a'*64,))
        self.assertEqual(labels, ('1. 2026-01-02 | USD 100.00 assumed | 3d delivery',))
        self.assertNotIn('private_note', repr(value))

    def test_unknown_is_not_zero_and_duplicate_labels_are_distinguished(self):
        a = SavedPlanSummary('a'*64, self.record['created_at'], None, None)
        b = SavedPlanSummary('b'*64, self.record['created_at'], None, None)
        ids, labels = plan_choices((a, b))
        self.assertEqual(ids, ('a'*64, 'b'*64))
        self.assertIn('compensation unknown', labels[0])
        self.assertIn('delivery unknown', labels[0])
        self.assertNotEqual(labels[0], labels[1])

    def test_rejects_malformed_values_and_duplicate_identity(self):
        stamp = self.record['created_at']
        for values in [('bad', stamp, '1.00', 1), ('a'*64, '2026-01-02', '1.00', 1),
                       ('a'*64, stamp, '1\n.00', 1), ('a'*64, stamp, '1.00', True),
                       ('a'*64, stamp, '1.00', 3651)]:
            with self.subTest(values=values), self.assertRaises(ValueError):
                SavedPlanSummary(*values)
        good = summarize_saved_plan(self.record)
        for rows in ([good], (good, good), (None,), (good,)*101):
            with self.subTest(rows=type(rows)), self.assertRaises(ValueError):
                plan_choices(rows)
