"""Real normalized fixtures and Council snapshot validation; no external calls."""
from copy import deepcopy
from datetime import datetime, timezone, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from nexus_exchange.award_revision_context import build_award_revision_context
from nexus_exchange.scout import _opportunity_key
from nexus_exchange.usaspending_transactions import _digest
from test_context_packet import PLAN, snapshot, rehash
from test_history_comparison import AWARD, view

NOW = datetime(2026, 12, 7, tzinfo=timezone.utc)


def selected():
    s = snapshot(held=True)
    s['context'].update(source='usaspending', lead_key=_opportunity_key('usaspending', AWARD))
    s['evaluated_at'] = NOW.isoformat(timespec='microseconds')
    s['source_hold'] = 'CONTRACTOR_INTELLIGENCE_ONLY'
    s['reasons'] = ['LOCAL_CHECKS_ONLY_NOT_INDEPENDENT_VERIFICATION', s['source_hold']]
    return rehash(s)


class AwardRevisionContextTests(unittest.TestCase):
    def inputs(self, **changes):
        data = view([('a','1',3)], [('a','1',-1)])
        args = dict(confirmed=True, inspect=Mock(side_effect=[selected(), selected()]),
                    read_history=Mock(return_value=data), permit=Mock(), clock=lambda: NOW)
        args.update(changes)
        return args

    def test_exact_binding_no_scoring_or_raw_transactions(self):
        args = self.inputs()
        result = build_award_revision_context(PLAN, AWARD, **args)
        self.assertEqual(result['comparison']['obligation_decreased'], 1)
        self.assertEqual(result['history_sha256'], _digest(args['read_history'].return_value))
        self.assertEqual(result['current_snapshot_sha256'], selected()['snapshot_sha256'])
        self.assertEqual(result['context_sha256'], _digest({k:v for k,v in result.items() if k != 'context_sha256'}))
        for key in ('history_used_for_scoring', 'current_decision', 'independently_verified',
                    'external_authority', 'dispatch_enabled', 'execution_eligible', 'release_eligible'):
            self.assertIs(result[key], False)
        self.assertNotIn('CONT_TX_', str(result))
        self.assertEqual(args['read_history'].call_count, 2)
        self.assertEqual(args['inspect'].call_count, 2)
        from nexus_exchange.award_revision_panel import revision_text
        rendered = revision_text(result, PLAN, AWARD)
        self.assertIn('HISTORICAL ONLY', rendered)
        self.assertIn('1 decreased', rendered)
        self.assertIn(result['context_sha256'], rendered)

    def test_consent_wrong_source_and_award(self):
        args = self.inputs(confirmed=1)
        with self.assertRaises(PermissionError):
            build_award_revision_context(PLAN, AWARD, **args)
        args['inspect'].assert_not_called()
        args = self.inputs(inspect=Mock(return_value=snapshot()))
        with self.assertRaises(ValueError):
            build_award_revision_context(PLAN, AWARD, **args)
        args['read_history'].assert_not_called()
        args = self.inputs()
        with self.assertRaises(ValueError):
            build_award_revision_context(PLAN, 'CONT_AWD_OTHER', **args)
        args['read_history'].assert_not_called()

    def test_halt_before_memory(self):
        args = self.inputs(permit=Mock(side_effect=[None, PermissionError('halt')]))
        with self.assertRaises(PermissionError):
            build_award_revision_context(PLAN, AWARD, **args)
        args['read_history'].assert_not_called()

    def test_scope_drift(self):
        changed = selected()
        changed['context']['lead_key'] = '1'*64
        rehash(changed)
        args = self.inputs(inspect=Mock(side_effect=[selected(), changed]))
        with self.assertRaises(ValueError):
            build_award_revision_context(PLAN, AWARD, **args)

    def test_memory_drift_same_counts(self):
        first = view([('a','1',3)], [('a','1',-1)])
        second = view([('a','1',4)], [('a','1',-1)])
        args = self.inputs(read_history=Mock(side_effect=[first, second]))
        with self.assertRaisesRegex(ValueError, 'changed during Council review'):
            build_award_revision_context(PLAN, AWARD, **args)

    def test_missing_future_and_tampered_history(self):
        future = selected()
        future['evaluated_at'] = (NOW-timedelta(days=2)).isoformat(timespec='microseconds')
        rehash(future)
        args = self.inputs(inspect=Mock(return_value=future))
        with self.assertRaisesRegex(ValueError, 'postdates'):
            build_award_revision_context(PLAN, AWARD, **args)
        args = self.inputs(read_history=Mock(return_value=view([('a','1',3)])))
        with self.assertRaisesRegex(ValueError, 'two retained'):
            build_award_revision_context(PLAN, AWARD, **args)
        corrupt = view([('a','1',3)], [('a','1',-1)])
        corrupt['transactions'][0]['obligation_cents'] = 12345
        args = self.inputs(read_history=Mock(return_value=corrupt))
        with self.assertRaises(ValueError):
            build_award_revision_context(PLAN, AWARD, **args)

    def test_runtime_facade_no_new_ledger_or_history_write(self):
        from nexus_exchange.runtime_guard import RuntimeGuard
        from nexus_exchange.scenario_council import ScenarioCouncil
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            with RuntimeGuard(root, clock=lambda: NOW) as guard:
                guard.resume()
                with patch.object(ScenarioCouncil, 'inspect', return_value=selected()) as inspect, \
                        patch('nexus_exchange.usaspending_history_vault.TransactionHistory.read',
                              return_value=view([('a','1',3)], [('a','1',-1)])) as read:
                    result = guard.inspect_award_revision_context(PLAN, award_id=AWARD, confirmed=True)
                    self.assertFalse(result['execution_eligible'])
                    self.assertEqual(read.call_count, 2)
                    self.assertEqual(inspect.call_count, 2)
                    self.assertFalse(guard._operator_active)
                    self.assertFalse((root/'council.sqlite3').exists())
                    self.assertFalse((root/'scout-usaspending-history.dpapi').exists())
                    guard.set()
                    with self.assertRaises(PermissionError):
                        guard.inspect_award_revision_context(PLAN, award_id=AWARD, confirmed=True)
                    self.assertEqual(read.call_count, 2)
