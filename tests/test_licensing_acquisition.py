import unittest
from copy import deepcopy

from nexus_exchange.licensing_acquisition import estimate_bundle

A = ('government', 'us', 'registration')
B = ('transport', 'us', 'broker-authority')
C = ('legal', 'ca', 'example-qualification')


def lead(key, gaps):
    return dict(id=key, status='REVIEW_REQUIRED', proposed_uncovered=gaps)


def plan(key, upfront=10000, annual=5000):
    return dict(requirement=key, upfront_usd_cents=upfront, annual_usd_cents=annual)


class AcquisitionTests(unittest.TestCase):
    def test_full_bundle_does_not_double_count_multi_requirement_lead(self):
        rows = [lead('a', [A, B]), lead('b', [A]), lead('c', [C])]
        before = deepcopy(rows)
        result = estimate_bundle(rows, [plan(A), plan(B)], halted=False)
        self.assertEqual(result['newly_fully_matched_scopes'], 2)
        self.assertEqual(result['partially_matched_scopes'], 0)
        self.assertEqual(result['remaining_unmatched_scopes'], 1)
        self.assertEqual(result['first_year_usd_cents'], 30000)
        self.assertEqual(rows, before)
        self.assertIs(result['external_authority'], False)
        self.assertIs(result['verified_requirements'], False)

    def test_partial_bundle_does_not_claim_unlocked_lead(self):
        result = estimate_bundle([lead('a', [A, B]), lead('b', [A]), lead('c', [])], [plan(A)], halted=False)
        self.assertEqual(result['newly_fully_matched_scopes'], 1)
        self.assertEqual(result['partially_matched_scopes'], 1)
        self.assertEqual(result['remaining_unmatched_scopes'], 1)
        self.assertEqual(result['already_matched_scopes'], 1)

    def test_reject_non_gap_and_duplicate_acquisitions(self):
        for plans in ([plan(C)], [plan(A), plan(A)]):
            with self.subTest(plans=plans), self.assertRaises(ValueError):
                estimate_bundle([lead('a', [A])], plans, halted=False)

    def test_reject_unknown_halt_or_active_execution_state(self):
        for halted in (True, None, 0):
            with self.subTest(halted=halted), self.assertRaises(PermissionError):
                estimate_bundle([lead('a', [A])], [plan(A)], halted=halted)
        with self.assertRaises(ValueError):
            estimate_bundle([dict(lead('a', [A]), status='CURRENT_REVIEWED_LICENSE')], [plan(A)], halted=False)

    def test_noninteger_negative_or_excessive_cost_rejected(self):
        for cost in (True, 1.1, '100', -1, 10**12+1):
            with self.subTest(cost=cost), self.assertRaises(ValueError):
                estimate_bundle([lead('a', [A])], [plan(A, upfront=cost)], halted=False)

    def test_zero_cost_and_no_acquisitions(self):
        zero = estimate_bundle([lead('a', [A])], [plan(A, 0, 0)], halted=False)
        self.assertEqual(zero['first_year_usd_cents'], 0)
        self.assertEqual(zero['newly_fully_matched_scopes'], 1)
        baseline = estimate_bundle([lead('a', [A])], [], halted=False)
        self.assertEqual(baseline['newly_fully_matched_scopes'], 0)
        self.assertEqual(baseline['remaining_unmatched_scopes'], 1)

    def test_invalid_shapes_fail_closed(self):
        for rows in ([lead('a', [A]), lead('a', [B])], [lead('a', [A, A])],
                     [lead('a', [('illegal key', 'us', 'x')])], [lead('a', [])] * 25,
                     [dict(lead('a', [A]), external_authority=True)]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                estimate_bundle(rows, [], halted=False)

    def test_order_independent_and_bounded(self):
        rows = [lead('b', [B, A]), lead('a', [A])]
        plans = [plan(B, 250, 100), plan(A, 500, 10)]
        self.assertEqual(estimate_bundle(rows, plans, halted=False),
                         estimate_bundle(list(reversed(rows)), list(reversed(plans)), halted=False))
        self.assertEqual(estimate_bundle(rows, plans, halted=False)['first_year_usd_cents'], 860)


if __name__ == '__main__':
    unittest.main()
