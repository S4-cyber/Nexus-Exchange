import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json

from nexus_exchange.history_retention import apply_retention, preview_retention
from nexus_exchange.usaspending_history import append_observation, history_for

AWARD = 'CONT_AWD_RETENTION'
OTHER = 'CONT_AWD_OTHER'
NOW = datetime(2026, 12, 6, tzinfo=timezone.utc)


def add(state, day, award=AWARD):
    raw = json.dumps(dict(results=[dict(id='CONT_TX_SYNTHETIC', type='A',
        action_date='2026-12-01', action_type='A', modification_number='0',
        federal_action_obligation=day)], page_metadata=dict(page=1,
        hasNext=False, hasPrevious=False, previous=None, next=None))).encode()
    return append_observation(state, [raw], award_id=award,
                              retrieved_at=NOW + timedelta(days=day))


def cutoff(day):
    return (NOW + timedelta(days=day)).isoformat()


class RetentionTests(unittest.TestCase):
    def setUp(self):
        self.state = add(add(add(add(None, 0), 0, OTHER), 1), 2)

    def preview(self, day=2):
        return preview_retention(self.state, award_id=AWARD, before=cutoff(day))

    def apply(self, plan, state=None, confirmed=True):
        return apply_retention(self.state if state is None else state,
            award_id=plan['award_id'], before=plan['before'],
            expected_plan_sha256=plan['plan_sha256'], confirmed=confirmed)

    def test_scoped_exclusive_cutoff_and_latest(self):
        original = deepcopy(self.state)
        plan = self.preview(1)
        self.assertEqual(plan['remove_count'], 1)
        self.assertEqual(plan['retained_scope_count'], 2)
        result = self.apply(plan)
        self.assertEqual(len(history_for(result, award_id=OTHER)['observations']), 1)
        self.assertEqual(len(history_for(result, award_id=AWARD)['observations']), 2)
        self.assertEqual(self.state, original)
        self.assertFalse(plan['external_authority'])
        self.assertEqual(self.preview(99)['remove_count'], 2)

    def test_drift_even_other_award_and_replay(self):
        plan = self.preview()
        for changed in (add(self.state, 1, OTHER), RetentionTests.apply(self, plan)):
            with self.assertRaises(ValueError):
                self.apply(plan, changed)

    def test_confirmation_and_scope_pins(self):
        plan = self.preview()
        for confirmed in (None, False, 1, 'yes'):
            with self.assertRaises(PermissionError):
                self.apply(plan, confirmed=confirmed)
        for field, value in (('award_id', OTHER), ('before', cutoff(1)),
                             ('plan_sha256', '0' * 64)):
            with self.assertRaises(ValueError):
                self.apply(dict(plan, **{field: value}))

    def test_empty_noop_and_invalid_input(self):
        self.assertEqual(self.apply(self.preview(0)), self.state)
        empty = preview_retention(self.state, award_id='CONT_AWD_ABSENT', before=cutoff(5))
        self.assertEqual(empty['remove_count'], 0)
        self.assertEqual(self.apply(empty), self.state)
        for invalid in ('2026-12-06', '2026-12-06T00:00:00Z', 'bad'):
            with self.assertRaises(ValueError):
                preview_retention(self.state, award_id=AWARD, before=invalid)
        corrupt = deepcopy(self.state)
        corrupt['batches'][0]['external_authority'] = True
        with self.assertRaises(ValueError):
            preview_retention(corrupt, award_id=AWARD, before=cutoff(2))

    def test_latest_preserves_monotonic_barrier(self):
        result = self.apply(self.preview(99))
        with self.assertRaises(ValueError):
            add(result, 0)
        self.assertEqual(len(history_for(add(result, 3), award_id=AWARD)['observations']), 2)


class RetentionVaultTests(unittest.TestCase):
    def setUp(self):
        RetentionTests.setUp(self)
        from unittest.mock import Mock
        from nexus_exchange.usaspending_history_vault import TransactionHistory
        self.permit = Mock()
        self.vault = TransactionHistory('.', permit=self.permit)
        self.vault._vault = Mock()
        self.vault._vault.load.return_value = self.state

    def test_preview_no_write_and_confirmed_apply(self):
        plan = self.vault.preview_retention(award_id=AWARD, before=cutoff(2))
        self.vault._vault.save.assert_not_called()
        kwargs = dict(award_id=AWARD, before=cutoff(2), expected_plan_sha256=plan['plan_sha256'])
        with self.assertRaises(PermissionError):
            self.vault.apply_retention(**kwargs)
        self.vault._vault.save.assert_not_called()
        report = self.vault.apply_retention(**kwargs, confirmed=True)
        self.assertEqual(report['removed_count'], 2)
        self.assertFalse(report['execution_eligible'])
        self.vault._vault.save.assert_called_once()
        self.assertEqual(self.vault._vault.save.call_args.args[1], RetentionTests.apply(self, plan))

    def test_halt_and_noop_and_stale_preview_no_write(self):
        plan = self.vault.preview_retention(award_id=AWARD, before=cutoff(2))
        kwargs = dict(award_id=AWARD, before=cutoff(2), expected_plan_sha256=plan['plan_sha256'], confirmed=True)
        self.permit.side_effect = [None, PermissionError('halt')]
        with self.assertRaises(PermissionError):
            self.vault.apply_retention(**kwargs)
        self.permit.side_effect = None
        self.vault._vault.load.return_value = add(self.state, 1, OTHER)
        with self.assertRaises(ValueError):
            self.vault.apply_retention(**kwargs)
        plan = self.vault.preview_retention(award_id=AWARD, before=cutoff(0))
        self.assertEqual(self.vault.apply_retention(award_id=AWARD, before=cutoff(0),
            expected_plan_sha256=plan['plan_sha256'], confirmed=True)['removed_count'], 0)
        self.vault._vault.save.assert_not_called()
