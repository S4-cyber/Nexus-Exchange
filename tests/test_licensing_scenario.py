import json
import unittest
from datetime import date
from unittest.mock import patch

from nexus_exchange.licensing_scenario import parse_scenario, evaluate_scenario, evaluate_current_scenario

NOW = date(2026, 12, 4)
A = ['government', 'us', 'registration']


def raw(entity='entity-a', acquisitions=None):
    if acquisitions is None:
        acquisitions = [dict(requirement=A, upfront_usd_cents=12345, annual_usd_cents=55)]
    return json.dumps(dict(version=1, entity=entity, acquisitions=acquisitions)).encode()


class ScenarioTests(unittest.TestCase):
    def test_parse_converts_json_key_to_tuple(self):
        entity, items = parse_scenario(raw())
        self.assertEqual(entity, 'entity-a')
        self.assertEqual(items, [dict(requirement=tuple(A), upfront_usd_cents=12345, annual_usd_cents=55)])
        self.assertEqual(parse_scenario(raw(acquisitions=[])), ('entity-a', []))

    def test_duplicate_unknown_and_nonfinite_fields_rejected(self):
        for data in (b'{"version":1,"version":1,"entity":"a","acquisitions":[]}',
                     b'{"version":1,"entity":"a","acquisitions":[],"authority":true}',
                     raw(acquisitions=[dict(requirement=A, upfront_usd_cents=float('nan'), annual_usd_cents=0)]),
                     b'{"version":true,"entity":"a","acquisitions":[]}',
                     raw(acquisitions=[dict(requirement=A, upfront_usd_cents=1, annual_usd_cents=0, approved=True)])):
            with self.subTest(data=data), self.assertRaises(ValueError):
                parse_scenario(data)

    def test_malformed_bounded_inputs(self):
        for data in (b'', b'\xff', b' ' * 32769, b'[' * 2000, 'not bytes', raw(entity='A'),
                     raw(acquisitions={}), raw(acquisitions=[dict(requirement=A, upfront_usd_cents=0, annual_usd_cents=0)] * 13)):
            with self.subTest(data=repr(data)[:50]), self.assertRaises(ValueError):
                parse_scenario(data)

    def test_bad_costs_keys_and_duplicates(self):
        for key, cost in ((A, True), (A, -1), (A, 10**12+1), (A, 1.0), (A, '1'),
                          (['bad space', 'us', 'a'], 0), (A[:2], 0), ('not-a-list', 0)):
            with self.subTest(key=key, cost=cost), self.assertRaises(ValueError):
                parse_scenario(raw(acquisitions=[dict(requirement=key, upfront_usd_cents=cost, annual_usd_cents=0)]))
        item = dict(requirement=A, upfront_usd_cents=1, annual_usd_cents=0)
        with self.assertRaises(ValueError):
            parse_scenario(raw(acquisitions=[item, item]))

    def test_halt_denies_before_parsing_or_evaluation(self):
        with patch('nexus_exchange.licensing_scenario.parse_scenario') as parse:
            for halted in (None, True, 0):
                with self.assertRaises(PermissionError):
                    evaluate_scenario(b'bad', {}, NOW, halted=halted)
            parse.assert_not_called()

    def test_pass_exact_entity_and_current_date_to_registry(self):
        current = {'fixture': True}
        with patch('nexus_exchange.licensing_scenario.estimate_registry_bundle') as estimate:
            estimate.return_value = {'scope_count': 1, 'external_authority': False}
            entity, report = evaluate_scenario(raw(), current, NOW, halted=False)
            self.assertEqual(entity, 'entity-a')
            self.assertEqual(report, estimate.return_value)
            estimate.assert_called_once_with(current, entity, NOW, [dict(requirement=tuple(A), upfront_usd_cents=12345, annual_usd_cents=55)], halted=False)

    def test_current_scenario_rejects_registry_date_and_permission_drift(self):
        from unittest.mock import Mock
        for states, days, permissions in (([{}, {'changed': True}], [NOW, NOW], [True]*4),
                                         ([{}, {}], [NOW, date(2026, 12, 5)], [True]*4),
                                         ([{}, {}], [NOW, NOW], [True, True, True, False])):
            with self.subTest(states=states, days=days, permissions=permissions), \
                    patch('nexus_exchange.licensing_scenario.evaluate_scenario', return_value=('entity-a', {})), \
                    self.assertRaises(PermissionError):
                evaluate_current_scenario(raw(), Mock(side_effect=states), Mock(side_effect=days),
                                          Mock(side_effect=permissions))

    def test_current_scenario_requires_explicit_permission_and_returns_snapshot(self):
        from unittest.mock import Mock
        load = Mock(return_value={})
        with self.assertRaises(PermissionError):
            evaluate_current_scenario(raw(), load, lambda: NOW, lambda: 1)
        load.assert_not_called()
        with patch('nexus_exchange.licensing_scenario.evaluate_scenario', return_value=('entity-a', {'scope_count': 2})):
            self.assertEqual(evaluate_current_scenario(raw(), load, lambda: NOW, lambda: True),
                             ('entity-a', NOW, {'scope_count': 2}))
        self.assertEqual(load.call_count, 2)


if __name__ == '__main__':
    unittest.main()
