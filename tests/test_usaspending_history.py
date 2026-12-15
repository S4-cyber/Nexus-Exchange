import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from nexus_exchange.usaspending_history import append_observation, history_for

AWARD = 'CONT_AWD_SYNTHETIC'
NOW = datetime(2026, 12, 6, tzinfo=timezone.utc)


def page(amount=-1, count=1):
    return json.dumps(dict(results=[dict(id=f'CONT_TX_SYNTHETIC_{i}', type='A',
        action_date='2026-12-01', action_type='A', modification_number=str(i),
        federal_action_obligation=amount, description='private@example.invalid')
        for i in range(count)], page_metadata=dict(page=1, hasNext=False,
        hasPrevious=False, previous=None, next=None))).encode()


class HistoryTests(unittest.TestCase):
    def add(self, state=None, amount=-1, offset=0, award=AWARD, count=1):
        return append_observation(state, [page(amount,count)], award_id=award,
                                  retrieved_at=NOW+timedelta(seconds=offset))

    def test_revision_and_reobservation(self):
        state = self.add()
        self.assertEqual(self.add(state), state)
        repeated = self.add(state, offset=1)
        revised = self.add(repeated, amount=3, offset=2)
        reverted = self.add(revised, offset=3)
        history = history_for(reverted, award_id=AWARD)
        self.assertEqual([x['obligation_cents'] for x in history['transactions']], [-100,-100,300,-100])
        self.assertEqual(len({x['revision_sha256'] for x in history['transactions']}), 2)
        self.assertFalse(history['snapshot_verified'])
        self.assertFalse(history['external_authority'])
        self.assertNotIn('private@example.invalid', json.dumps(reverted))
        self.assertEqual(len(state['batches']), 1)

    def test_missing_not_deleted_and_scope(self):
        state = self.add(count=2)
        state = self.add(state, offset=1, count=0)
        state = self.add(state, award='CONT_AWD_OTHER')
        history = history_for(state, award_id=AWARD)
        self.assertEqual(len(history['transactions']), 2)
        self.assertEqual(len(history['observations']), 2)
        self.assertEqual(len(history_for(state, award_id='CONT_AWD_OTHER')['transactions']), 1)

    def test_conflicting_and_old_observations(self):
        state = self.add(offset=2)
        for offset in (1,2):
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                self.add(state, amount=9, offset=offset)
        self.assertEqual(len(state['batches']),1)

    def test_invalid_history(self):
        for change in ('amount','authority','extra'):
            state = self.add()
            batch = state['batches'][0]
            if change == 'amount':
                batch['transactions'][0]['obligation_cents'] = 9
            elif change == 'authority':
                batch['external_authority'] = True
            else:
                batch['private'] = 'unexpected'
            with self.subTest(change=change), self.assertRaises(ValueError):
                history_for(state, award_id=AWARD)

    def test_capacity_and_no_mutation(self):
        state = self.add()
        with patch('nexus_exchange.usaspending_history.MAX_HISTORY_BYTES', 100):
            with self.assertRaises(ValueError):
                self.add(state, offset=1)
        self.assertEqual(len(state['batches']),1)


if __name__ == '__main__':
    unittest.main()
