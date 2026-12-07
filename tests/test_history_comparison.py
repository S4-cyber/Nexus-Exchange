"""Synthetic provenance and revision comparisons; no provider access or writes."""
import copy
import json
import unittest
from datetime import datetime, timedelta, timezone

from nexus_exchange.usaspending_history import append_observation, history_for
from nexus_exchange import usaspending_history as history
from nexus_exchange.history_panel import inspect_text

AWARD = 'CONT_AWD_SYNTHETIC'
NOW = datetime(2026, 12, 6, tzinfo=timezone.utc)


def page(rows):
    return json.dumps(dict(results=[dict(id='CONT_TX_' + tx, type='A',
        action_date='2026-12-01', action_type='A', modification_number=mod,
        federal_action_obligation=amount) for tx, mod, amount in rows],
        page_metadata=dict(page=1, hasNext=False, hasPrevious=False,
                           previous=None, next=None))).encode()


def view(first, second=None):
    state = append_observation(None, [page(first)], award_id=AWARD, retrieved_at=NOW)
    if second is not None:
        state = append_observation(state, [page(second)], award_id=AWARD,
                                   retrieved_at=NOW + timedelta(seconds=1))
    return history_for(state, award_id=AWARD)


class HistoryComparisonTests(unittest.TestCase):
    def compare(self, row):
        return history.compare_retained_observations(row, award_id=AWARD)

    def test_revision_and_membership_categories(self):
        row = view([('a','1',10), ('b','1',4), ('c','1',None), ('d','1',2), ('e','1',3)],
                   [('a','1',-5), ('b','2',4), ('c','1',8), ('e','1',3), ('f','1',7)])
        before = copy.deepcopy(row)
        result = self.compare(row)
        self.assertEqual((result['only_latest'], result['only_previous'], result['revised'],
                          result['unchanged']), (1, 1, 3, 1))
        self.assertEqual((result['obligation_decreased'], result['obligation_increased'],
                          result['obligation_unknown_transition']), (1, 0, 1))
        self.assertEqual(result['previous_batch_sha256'], row['observations'][0]['batch_sha256'])
        self.assertEqual(result['latest_batch_sha256'], row['observations'][1]['batch_sha256'])
        self.assertFalse(result['snapshot_verified'])
        self.assertFalse(result['external_authority'])
        self.assertFalse(result['execution_eligible'])
        self.assertEqual(row, before)

    def test_missing_is_not_deletion_and_empty_is_not_no_change(self):
        result = self.compare(view([('a','1',5)], []))
        self.assertEqual(result['only_previous'], 1)
        self.assertEqual(result['only_latest'], 0)
        self.assertNotIn('deleted', result)
        self.assertIsNone(self.compare(view([('a','1',5)])))

    def test_same_revision_and_increase(self):
        result = self.compare(view([('a','1',1), ('b','1',2)], [('a','1',1), ('b','1',3)]))
        self.assertEqual((result['unchanged'], result['revised'], result['obligation_increased']), (1, 1, 1))

    def test_scope_digest_and_authority_tampering(self):
        original = view([('a','1',1)], [('a','1',2)])
        for mutate in (
            lambda x: x.update(award_id='CONT_AWD_OTHER'),
            lambda x: x.update(external_authority=True),
            lambda x: x['transactions'][1].update(obligation_cents=99),
            lambda x: x['transactions'][1].update(revision_sha256='a'*64),
            lambda x: x['transactions'].append(copy.deepcopy(x['transactions'][1])),
            lambda x: x['observations'].reverse(),
            lambda x: x['transactions'][1].update(batch_sha256='0'*64),
            lambda x: x['observations'][1].update(coverage='page_cap_reached'),
        ):
            row = copy.deepcopy(original)
            mutate(row)
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.compare(row)

    def test_native_text_explains_comparison_limit(self):
        row = view([('a','1',1), ('b','1',4)], [('a','1',-1), ('c','1',2)])
        text = inspect_text(lambda **kw: row, lambda: False, AWARD)
        self.assertIn('1 only latest · 1 only previous · 1 revised · 0 unchanged', text)
        self.assertIn('not proof of new or deleted transactions', text)
        self.assertIn('1 decreased', text)

    def test_native_text_withholds_unvalidated_comparison(self):
        row = view([('a','1',1)], [('a','1',2)])
        row['transactions'][1]['revision_sha256'] = 'a'*64
        text = inspect_text(lambda **kw: row, lambda: False, AWARD)
        self.assertIn('Comparison unavailable', text)
        self.assertNotIn('1 revised', text)
