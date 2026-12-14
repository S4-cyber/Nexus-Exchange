"""Exact archived provenance check; never an external-source verification."""
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import unittest
from unittest.mock import patch

from nexus_exchange.licensing import empty, stage_scout
from nexus_exchange.licensing_audit import audit_retained
from test_licensing_demand_registry import notice, queue

NOW = datetime(2026, 12, 4, 2, tzinfo=timezone.utc)
PATH = Path('/unused-fixture')


def archive_row(**changes):
    row = notice()
    row = {k: v for k, v in row.items() if k not in ('requirements', 'status')}
    row.update(research_candidate=False, cash_exposure=None)
    row.update(changes)
    return row


def report(*rows, **changes):
    result = dict(format='nexus-scout-history-v1', evaluated_at=NOW.isoformat(),
                  source_filter='sam', matched=len(rows), returned=len(rows),
                  truncated=False, leads=list(rows))
    result.update(changes)
    return result


class AuditTests(unittest.TestCase):
    def setUp(self):
        row = notice()
        self.state = stage_scout(empty(), row, queue(row), 'fixture-a', confirmed=True)
        self.identifier = self.state['opportunities'][0]['id']

    def run_audit(self, value, halt=lambda: False):
        with patch('nexus_exchange.licensing_audit._open_archive') as opened:
            store = opened.return_value.__enter__.return_value
            store.browse.return_value = value
            result = audit_retained(self.state, self.identifier, PATH, now=NOW, halt_check=halt)
            opened.assert_called_once_with(PATH)
            store.browse.assert_called_once_with(now=NOW, source='sam', lead_key='a'*64,
                                                 limit=1, halted=False)
            return result

    def test_exact_historical_match_keeps_source_holds(self):
        before = deepcopy(self.state)
        row = archive_row(blockers=['HISTORICAL_OBSERVATION_REVALIDATION_REQUIRED', 'OBSERVATION_STALE'])
        result = self.run_audit(report(row))
        self.assertEqual(result['status'], 'ARCHIVE_MATCH')
        self.assertIn('OBSERVATION_STALE', result['blockers'])
        self.assertIs(result['external_authority'], False)
        self.assertIs(result['execution_eligible'], False)
        self.assertEqual(self.state, before)
        self.assertNotIn('fixture-a', repr(result))

    def test_newer_observation_and_metadata_drift(self):
        for row in (archive_row(observation_sha256='e'*64, retrieved_at='2026-12-04T00:30:00+00:00'),
                    archive_row(title='Changed without new pin'), archive_row(source_url='https://example.invalid/changed')):
            with self.subTest(row=row):
                self.assertEqual(self.run_audit(report(row))['status'], 'ARCHIVE_CHANGED')

    def test_absent_is_not_ineligible_or_verified(self):
        result = self.run_audit(report())
        self.assertEqual(result['status'], 'ARCHIVE_NOT_FOUND')
        self.assertIsNone(result['latest_observation_sha256'])
        self.assertIs(result['execution_eligible'], False)

    def test_wrong_scope_partial_or_forged_report_rejected(self):
        bad = (report(archive_row(key='f'*64)), report(archive_row(source='ted')),
               report(archive_row(), source_filter='ted'), report(archive_row(), matched=2, truncated=True),
               report(archive_row(execution_eligible=True)), report(archive_row(), evaluated_at='2026-12-03T00:00:00+00:00'))
        for value in bad:
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.run_audit(value)

    def test_halt_before_open(self):
        with patch('nexus_exchange.licensing_audit._open_archive') as opened:
            with self.assertRaises(PermissionError):
                audit_retained(self.state, self.identifier, PATH, now=NOW, halt_check=lambda: True)
            opened.assert_not_called()

    def test_halt_after_read(self):
        with self.assertRaises(PermissionError):
            self.run_audit(report(archive_row()), halt=iter([False, True]).__next__)

    def test_future_observation_cannot_match(self):
        with self.assertRaises(ValueError):
            self.run_audit(report(archive_row(retrieved_at='2026-12-05T00:00:00+00:00')))

    def test_invalid_selection_or_clock_before_open(self):
        with patch('nexus_exchange.licensing_audit._open_archive') as opened:
            for ident, now in [('wrong', NOW), (self.identifier, NOW.replace(tzinfo=None))]:
                with self.assertRaises(ValueError):
                    audit_retained(self.state, ident, PATH, now=now, halt_check=lambda: False)
            opened.assert_not_called()
