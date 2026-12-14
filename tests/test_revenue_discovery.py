import unittest
from dataclasses import FrozenInstanceError

from nexus_exchange.revenue_discovery import planning_sources


class RevenueDiscoveryTests(unittest.TestCase):
    def test_sources_ranked_and_unique(self):
        rows = planning_sources()
        self.assertEqual(len(rows), 10)
        self.assertEqual(len({r.source_id for r in rows}), len(rows))
        self.assertEqual(rows, tuple(sorted(rows, key=lambda r: (-r.priority, r.source_id))))

    def test_treasury_not_operating_revenue(self):
        rows = planning_sources(lane='treasury')
        self.assertEqual({r.source_id for r in rows}, {'treasury_direct', 'treasury_auctions'})
        self.assertTrue(all(r.economic_kind == 'investment_return' for r in rows))
        self.assertTrue(all(r.capital_required == 'yes' for r in rows))

    def test_claimant_sources_never_earned_revenue(self):
        rows = planning_sources(lane='asset_recovery')
        self.assertEqual(len(rows), 5)
        self.assertTrue(all(r.economic_kind == 'owner_asset_recovery' for r in rows))
        self.assertTrue(all(r.access_mode == 'owner_manual_only' for r in rows))
        self.assertTrue(all(not r.execution_authority for r in rows))

    def test_zero_capital_excludes_unknown_and_recovery(self):
        rows = planning_sources(zero_capital_service_only=True)
        self.assertEqual({r.source_id for r in rows}, {'erate', 'cal_eprocure', 'ramp_la'})
        self.assertTrue(all(r.economic_kind == 'potential_service_revenue' for r in rows))
        self.assertEqual(planning_sources(lane='treasury', zero_capital_service_only=True), ())

    def test_never_grants_authority(self):
        for row in planning_sources():
            self.assertIs(row.runtime_enabled, False)
            self.assertIs(row.execution_authority, False)
            self.assertIs(row.terms_verified, False)
            self.assertTrue(row.documentation.startswith('https://'))
        with self.assertRaises(FrozenInstanceError):
            planning_sources()[0].runtime_enabled = True

    def test_strict_filters(self):
        for lane in ('unknown', '', [], True):
            with self.subTest(lane=lane), self.assertRaises(ValueError):
                planning_sources(lane=lane)
        for flag in (1, 'yes', None, []):
            with self.subTest(flag=flag), self.assertRaises(ValueError):
                planning_sources(zero_capital_service_only=flag)
