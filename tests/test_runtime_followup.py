import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

from nexus_exchange.runtime_followup import run_followup_action

DRAFT = 'a'*64
RECIPIENT = 'b'*64
NOW = datetime(2026, 12, 3, tzinfo=timezone.utc)


class RuntimeFollowupTests(unittest.TestCase):
    def setUp(self):
        self.archive = Mock()
        self.preview = Mock(return_value={'draft_id': DRAFT, 'recipient_id': RECIPIENT})
        self.scope = Mock(return_value=(DRAFT, RECIPIENT))
        self.permit = Mock()

    def run_action(self, action, **changes):
        args = dict(expected=self.preview.return_value, confirmed=True, preview=self.preview,
                    scope=self.scope, permit=self.permit, now=NOW)
        args.update(changes)
        return run_followup_action(self.archive, action, DRAFT, RECIPIENT, **args)

    def test_decline_before_callbacks(self):
        for confirmed in (False, 1, None):
            with self.assertRaises(PermissionError):
                self.run_action('retain', confirmed=confirmed)
        self.permit.assert_not_called()
        self.preview.assert_not_called()
        self.scope.assert_not_called()
        self.assertEqual(self.archive.mock_calls, [])

    def test_invalid_action_and_mismatched_scope(self):
        with self.assertRaises(ValueError):
            self.run_action('send')
        self.scope.return_value = (DRAFT, 'c'*64)
        with self.assertRaises(ValueError):
            self.run_action('retain')
        self.assertEqual(self.archive.mock_calls, [])

    @patch('nexus_exchange.runtime_followup.retain_reviewed_followup')
    def test_retain_uses_bound_preview_and_no_authority(self, retain):
        result = self.run_action('retain')
        retain.assert_called_once()
        args, kw = retain.call_args
        self.assertEqual(args, (self.archive, self.preview.return_value))
        self.assertEqual(kw['preview'](), self.preview.return_value)
        self.assertIs(kw['confirmed'], True)
        self.assertEqual(result, dict(state='RETAINED', historical_only=True, external_authority=False, send_enabled=False))
        self.preview.return_value = {'draft_id': DRAFT, 'recipient_id': 'c'*64}
        with self.assertRaises(ValueError):
            kw['preview']()

    @patch('nexus_exchange.runtime_followup.recall_reviewed_followup')
    def test_recall_only_returns_status_not_payload(self, recall):
        recall.return_value = None
        self.assertEqual(self.run_action('recall')['state'], 'ABSENT')
        recall.return_value = object()
        result = self.run_action('recall')
        self.assertEqual(result['state'], 'MATCHED')
        self.assertEqual(set(result), {'state', 'historical_only', 'external_authority', 'send_enabled'})

    def test_forget_historical_scope_and_latched_guard(self):
        def forget(draft, recipient, **kw):
            self.assertEqual((draft, recipient), (DRAFT, RECIPIENT))
            self.assertIs(kw['halt_check'](), False)
            self.scope.return_value = (DRAFT, 'c'*64)
            self.assertIs(kw['halt_check'](), True)
            self.scope.return_value = (DRAFT, RECIPIENT)
            self.assertIs(kw['halt_check'](), True)
            raise PermissionError('fixture stopped')
        self.archive.forget.side_effect = forget
        with self.assertRaises(PermissionError):
            self.run_action('forget', expected=None)
        self.preview.assert_not_called()

    def test_forget_without_preview_and_no_false_success(self):
        self.archive.forget.return_value = True
        self.assertEqual(self.run_action('forget', expected=None)['state'], 'FORGOTTEN')
        self.archive.forget.return_value = False
        self.assertEqual(self.run_action('forget', expected=None)['state'], 'ABSENT')
        self.archive.forget.return_value = 1
        with self.assertRaises(ValueError):
            self.run_action('forget', expected=None)
        self.preview.assert_not_called()
        with self.assertRaises(ValueError):
            self.run_action('forget')

    def test_halt_before_scope_io(self):
        self.permit.side_effect = PermissionError('fixture halt')
        with self.assertRaises(PermissionError):
            self.run_action('retain')
        self.scope.assert_not_called()
        self.assertEqual(self.archive.mock_calls, [])

    @patch('nexus_exchange.runtime_followup.retain_reviewed_followup')
    def test_scope_rechecked_before_return(self, retain):
        retain.side_effect = lambda *a, **k: setattr(self.scope, 'return_value', (DRAFT, 'c'*64))
        with self.assertRaises(ValueError):
            self.run_action('retain')


if __name__ == '__main__':
    unittest.main()
