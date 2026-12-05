import unittest
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from nexus_exchange.licensing_scout import project_history, read_queue

NOW = datetime(2026, 12, 4, tzinfo=timezone.utc)


def lead(source='sam', key='a'*64, pin='b'*64):
    return dict(source=source, key=key, observation_sha256=pin,
                title='Synthetic notice', source_url='https://example.invalid/notice',
                retrieved_at=NOW.isoformat(timespec='microseconds'),
                blockers=['HISTORICAL_OBSERVATION_REVALIDATION_REQUIRED'],
                research_candidate=False, execution_eligible=False,
                external_authority=False, cash_exposure=None)


def history(*rows, matched=None):
    return dict(format='nexus-scout-history-v1', evaluated_at=NOW.isoformat(),
                returned=len(rows), matched=len(rows) if matched is None else matched,
                truncated=matched is not None and matched>len(rows), leads=list(rows))


class LicensingScoutTests(unittest.TestCase):
    def test_exact_provenance_and_unknown_requirements(self):
        row = lead()
        original = deepcopy(row)
        result = project_history(history(row))
        self.assertEqual(row, original)
        candidate = result['candidates'][0]
        for field in ('key','source','observation_sha256','retrieved_at','source_url','blockers'):
            self.assertEqual(candidate[field], row[field])
        self.assertIsNone(candidate['requirements'])
        self.assertEqual(candidate['status'], 'REVIEW_REQUIRED')
        self.assertIs(candidate['external_authority'], False)
        self.assertIs(candidate['execution_eligible'], False)
        self.assertFalse(result['external_authority'])

    def test_historical_awards_excluded_and_coverage_visible(self):
        result = project_history(history(lead('usaspending'), lead(), matched=102))
        self.assertEqual(result['excluded_historical_awards'], 1)
        self.assertEqual(result['returned'], 1)
        self.assertEqual(result['archive_matched'], 102)
        self.assertTrue(result['incomplete'])

    def test_capped_and_duplicate_rejected(self):
        rows = [lead(key=f'{i:064x}') for i in range(25)]
        result = project_history(history(*rows))
        self.assertEqual(result['returned'], 24)
        self.assertTrue(result['incomplete'])
        with self.assertRaises(ValueError):
            project_history(history(rows[0], rows[0]))

    def test_unknown_or_authority_flags_fail_closed(self):
        for field, value in [('source','unknown'), ('external_authority',0),
                             ('execution_eligible',True), ('research_candidate',True),
                             ('cash_exposure',0), ('observation_sha256','bad'),
                             ('blockers',[]), ('retrieved_at','yesterday')]:
            row = lead()
            row[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                project_history(history(row))

    def test_count_and_truncation_mismatch_rejected(self):
        for field, value in [('returned',True), ('matched',0), ('truncated',True)]:
            report = history(lead())
            report[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                project_history(report)

    def test_halt_before_open_and_after_read(self):
        with patch('nexus_exchange.licensing_scout._open_archive') as open_archive:
            with self.assertRaises(PermissionError):
                read_queue(Path('/unused'), now=NOW, halt_check=lambda:True)
            open_archive.assert_not_called()
            store = open_archive.return_value.__enter__.return_value
            store.browse.return_value = history(lead())
            with self.assertRaises(PermissionError):
                read_queue(Path('/unused'), now=NOW, halt_check=iter([False,True]).__next__)
            store.browse.assert_called_once_with(now=NOW, limit=100, halted=False)

    def test_reader_rejects_missing_clock_and_returns_projection(self):
        with patch('nexus_exchange.licensing_scout._open_archive') as open_archive:
            with self.assertRaises(ValueError):
                read_queue(Path('/unused'), now=NOW.replace(tzinfo=None), halt_check=lambda:False)
            open_archive.assert_not_called()
            store = open_archive.return_value.__enter__.return_value
            store.browse.return_value = history(lead())
            result = read_queue(Path('/unused'), now=NOW, halt_check=lambda:False)
            self.assertEqual(result['returned'], 1)
            self.assertFalse(result['external_authority'])


if __name__ == '__main__':
    unittest.main()
