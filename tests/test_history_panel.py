import unittest
from unittest.mock import Mock

from nexus_exchange.history_panel import inspect_text, UNAVAILABLE

AWARD = 'CONT_AWD_FIXTURE'


def report():
    return dict(award_id=AWARD, observations=[
        dict(award_id=AWARD, retrieved_at='2026-12-06T00:00:00+00:00',
             batch_sha256='a'*64, transaction_count=1, coverage='pagination_terminated')],
        transactions=[dict(batch_sha256='a'*64, award_id=AWARD, obligation_cents=-100)],
        snapshot_verified=False, external_authority=False, execution_eligible=False)


class HistoryPanelTests(unittest.TestCase):
    def test_explicit_scoped_read(self):
        read = Mock(return_value=report())
        output = inspect_text(read, lambda: False, AWARD)
        read.assert_called_once_with(award_id=AWARD, confirmed=True)
        self.assertIn('Latest batch: 1', output)
        self.assertIn('1 negative', output)
        self.assertIn('not live', output)

    def test_invalid_scope_or_busy_never_reads(self):
        read = Mock()
        for busy, award in [(True, AWARD), (None, AWARD), (False, '../bad')]:
            self.assertEqual(inspect_text(read, lambda: busy, award), UNAVAILABLE)
        read.assert_not_called()

    def test_reject_mismatched_scope_authority_and_counts(self):
        for field, value in [('award_id', 'CONT_AWD_OTHER'), ('external_authority', True),
                             ('transactions', []), ('snapshot_verified', True)]:
            row = report()
            row[field] = value
            self.assertEqual(inspect_text(lambda **kw: row, lambda: False, AWARD), UNAVAILABLE)

    def test_empty_and_sanitized_error(self):
        row = report()
        row.update(observations=[], transactions=[])
        self.assertIn('No retained observations', inspect_text(lambda **kw: row, lambda: False, AWARD))
        read = Mock(side_effect=OSError('private path'))
        self.assertEqual(inspect_text(read, lambda: False, AWARD), UNAVAILABLE)

    def test_latest_only_counts_and_cap(self):
        row = report()
        row['observations'].append(dict(award_id=AWARD, retrieved_at='2026-12-07T00:00:00+00:00',
            batch_sha256='b'*64, transaction_count=1, coverage='page_cap_reached'))
        row['transactions'].append(dict(batch_sha256='b'*64, award_id=AWARD, obligation_cents=None))
        output = inspect_text(lambda **kw: row, lambda: False, AWARD)
        self.assertIn('2 retained batches', output)
        self.assertIn('0 negative · 1 unknown', output)
        self.assertIn('page cap reached', output)

    def test_reject_wrong_event_scope_and_noninteger_amount(self):
        for field, value in [('award_id', 'CONT_AWD_OTHER'), ('obligation_cents', True)]:
            row = report()
            row['transactions'][0][field] = value
            self.assertEqual(inspect_text(lambda **kw: row, lambda: False, AWARD), UNAVAILABLE)
