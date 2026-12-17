"""Bounded refresh orchestration with explicitly mocked archive and registry."""
from datetime import datetime, timezone
import unittest
from unittest.mock import patch

from nexus_exchange.licensing_audit import prepare_retained_refresh

NOW = datetime(2026, 12, 4, 2, tzinfo=timezone.utc)
CURRENT = {'opportunities': [{'id': 'fixture', 'entity': 'owner'}]}
CANDIDATE = {'retrieved_at': '2026-12-04T01:00:00+00:00'}
VIEW = {'candidates': [CANDIDATE]}


class RefreshTests(unittest.TestCase):
    def run_plan(self, status='ARCHIVE_CHANGED', halt=lambda: False, candidate=VIEW):
        with patch('nexus_exchange.licensing_audit._inspect_retained',
                   return_value=({'status': status}, candidate)) as inspect, \
                patch('nexus_exchange.licensing_audit.stage_scout',
                      return_value={'replacement': True}) as stage:
            result = prepare_retained_refresh(CURRENT, 'fixture', 'archive', now=NOW, halt_check=halt)
            inspect.assert_called_once_with(CURRENT, 'fixture', 'archive', now=NOW, halt_check=halt)
            stage.assert_called_once_with(CURRENT, CANDIDATE, VIEW, 'owner', confirmed=True)
            return result

    def test_exact_changed_scope_reuses_registry_transition(self):
        self.assertEqual(self.run_plan(), {'replacement': True})

    def test_match_or_absence_never_stages(self):
        for status in ('ARCHIVE_MATCH', 'ARCHIVE_NOT_FOUND'):
            with patch('nexus_exchange.licensing_audit._inspect_retained',
                       return_value=({'status': status}, VIEW)), \
                    patch('nexus_exchange.licensing_audit.stage_scout') as stage:
                with self.assertRaises(ValueError):
                    prepare_retained_refresh(CURRENT, 'fixture', 'archive', now=NOW, halt_check=lambda: False)
                stage.assert_not_called()

    def test_halt_after_inspection_blocks_transition(self):
        with patch('nexus_exchange.licensing_audit._inspect_retained',
                   return_value=({'status': 'ARCHIVE_CHANGED'}, VIEW)), \
                patch('nexus_exchange.licensing_audit.stage_scout') as stage:
            with self.assertRaises(PermissionError):
                prepare_retained_refresh(CURRENT, 'fixture', 'archive', now=NOW, halt_check=lambda: True)
            stage.assert_not_called()

    def test_halt_after_transition_discards_result(self):
        with patch('nexus_exchange.licensing_audit._inspect_retained',
                   return_value=({'status': 'ARCHIVE_CHANGED'}, VIEW)), \
                patch('nexus_exchange.licensing_audit.stage_scout', return_value={'replacement': True}):
            with self.assertRaises(PermissionError):
                prepare_retained_refresh(CURRENT, 'fixture', 'archive', now=NOW,
                                         halt_check=iter([False, True]).__next__)
