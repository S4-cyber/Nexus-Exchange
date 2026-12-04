import unittest
from unittest.mock import Mock

from nexus_exchange.followup_controls import request_archive_action

DRAFT = 'a' * 64
RECIPIENT = 'b' * 64
PREVIEW = dict(draft_id=DRAFT, recipient_id=RECIPIENT, head='c' * 64, body='synthetic draft')


class FollowupControlsTests(unittest.TestCase):
    def setUp(self):
        self.preview = dict(PREVIEW)
        self.permit = Mock()
        self.current = Mock(return_value=True)
        self.confirm = Mock(return_value=True)
        self.dispatch = Mock(return_value=self.result('RETAINED'))

    @staticmethod
    def result(state):
        return dict(state=state, historical_only=True, external_authority=False, send_enabled=False)

    def request(self, action='retain', **changes):
        args = dict(expected=self.preview, permit=self.permit, still_current=self.current,
                    confirm=self.confirm, dispatch=self.dispatch)
        args.update(changes)
        return request_archive_action(action, DRAFT, RECIPIENT, **args)

    def test_exact_confirmed_retain(self):
        self.assertEqual(self.request(), 'RETAINED')
        self.dispatch.assert_called_once_with('followup_retain', draft_id=DRAFT,
            recipient_id=RECIPIENT, expected=PREVIEW, confirmed=True)

    def test_decline_or_non_boolean_confirmation_never_dispatches(self):
        for answer in (False, None, 1):
            self.confirm.return_value = answer
            self.assertIsNone(self.request())
        self.dispatch.assert_not_called()

    def test_selection_changed_during_confirmation(self):
        self.confirm.side_effect = lambda: (setattr(self.current, 'return_value', False) or True)
        with self.assertRaises(ValueError):
            self.request()
        self.dispatch.assert_not_called()

    def test_preview_mutated_during_confirmation(self):
        self.confirm.side_effect = lambda: (self.preview.update(body='changed') or True)
        with self.assertRaises(ValueError):
            self.request()
        self.dispatch.assert_not_called()

    def test_halt_during_confirmation(self):
        self.permit.side_effect = [None, PermissionError('halt')]
        with self.assertRaises(PermissionError):
            self.request()
        self.dispatch.assert_not_called()

    def test_forget_needs_exact_selection_but_no_current_preview(self):
        self.dispatch.return_value = self.result('FORGOTTEN')
        self.assertEqual(self.request('forget', expected=None), 'FORGOTTEN')
        self.dispatch.assert_called_once_with('followup_forget', draft_id=DRAFT,
            recipient_id=RECIPIENT, expected=None, confirmed=True)

    def test_recall_absent_is_not_match(self):
        self.dispatch.return_value = self.result('ABSENT')
        self.assertEqual(self.request('recall'), 'ABSENT')

    def test_mismatched_scope_or_missing_preview_cannot_be_confirmed(self):
        for expected in (None, dict(PREVIEW, recipient_id='d' * 64)):
            with self.assertRaises(ValueError):
                self.request(expected=expected)
        self.confirm.assert_not_called()
        self.dispatch.assert_not_called()

    def test_unknown_action_or_preview_for_forget_rejected(self):
        for action in ('send', 'forget'):
            with self.assertRaises(ValueError):
                self.request(action)
        self.confirm.assert_not_called()
        self.dispatch.assert_not_called()

    def test_bad_result_or_authority_rejected(self):
        for result in (self.result('MATCHED'), dict(self.result('RETAINED'), send_enabled=True),
                       dict(self.result('RETAINED'), body='private'),
                       dict(self.result('RETAINED'), external_authority=0), None):
            self.dispatch.return_value = result
            with self.assertRaises(ValueError):
                self.request()

    def test_halt_after_dispatch_withholds_status(self):
        self.permit.side_effect = [None, None, PermissionError('halt')]
        with self.assertRaises(PermissionError):
            self.request()
        self.dispatch.assert_called_once()

    def test_selection_not_current_before_confirmation(self):
        self.current.return_value = False
        with self.assertRaises(ValueError):
            self.request()
        self.confirm.assert_not_called()
        self.dispatch.assert_not_called()
