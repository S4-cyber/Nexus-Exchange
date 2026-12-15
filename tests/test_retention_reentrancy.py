"""Owner-thread callback reentry must invalidate retention consent."""
import unittest
from unittest.mock import Mock

from nexus_exchange.retention_panel import RetentionSelection, UNAVAILABLE, APPLY_UNCERTAIN

AWARD = 'CONT_AWD_FIXTURE'
BEFORE = '2026-12-06T00:00:00+00:00'


def plan():
    return dict(format='nexus-history-retention-v1', award_id=AWARD, before=BEFORE,
                state_sha256='a'*64, plan_sha256='b'*64, remove_batch_sha256=['c'*64],
                remove_count=1, retained_scope_count=2,
                external_authority=False, execution_eligible=False)


class RetentionReentrancyTests(unittest.TestCase):
    def setUp(self):
        self.preview = Mock(side_effect=lambda **kw: plan())
        self.apply = Mock(return_value=dict(award_id=AWARD, removed_count=1,
                         external_authority=False, execution_eligible=False))
        self.blocked = Mock(return_value=False)
        self.selection = RetentionSelection(self.preview, self.apply, self.blocked)

    def test_preview_callback_reset_cannot_restore_confirmation(self):
        def interrupted(**kw):
            self.selection.reset()
            return plan()
        self.preview.side_effect = interrupted
        self.assertEqual(self.selection.preview(AWARD, BEFORE), UNAVAILABLE)
        self.assertFalse(self.selection.ready)
        self.assertEqual(self.selection.apply(AWARD, BEFORE, True), UNAVAILABLE)
        self.apply.assert_not_called()

    def test_permission_callback_reset_prevents_apply_dispatch(self):
        self.selection.preview(AWARD, BEFORE)
        def interrupted():
            self.selection.reset()
            return False
        self.blocked.side_effect = interrupted
        self.assertEqual(self.selection.apply(AWARD, BEFORE, True), UNAVAILABLE)
        self.apply.assert_not_called()

    def test_nested_preview_is_rejected_and_invalidates_outer(self):
        def interrupted(**kw):
            self.preview.side_effect = None
            self.preview.return_value = plan()
            self.assertEqual(self.selection.preview(AWARD, BEFORE), UNAVAILABLE)
            return plan()
        self.preview.side_effect = interrupted
        self.assertEqual(self.selection.preview(AWARD, BEFORE), UNAVAILABLE)
        self.assertFalse(self.selection.ready)
        self.assertEqual(self.preview.call_count, 1)

    def test_apply_in_progress_does_not_admit_new_preview(self):
        self.selection.preview(AWARD, BEFORE)
        def interrupted(**kw):
            self.assertEqual(self.selection.preview(AWARD, BEFORE), UNAVAILABLE)
            return dict(award_id=AWARD, removed_count=1,
                        external_authority=False, execution_eligible=False)
        self.apply.side_effect = interrupted
        self.assertEqual(self.selection.apply(AWARD, BEFORE, True), APPLY_UNCERTAIN)
        self.assertFalse(self.selection.ready)
        self.assertEqual(self.preview.call_count, 1)
        self.assertEqual(self.apply.call_count, 1)

    def test_fresh_preview_after_interrupt_remains_possible(self):
        self.selection.reset()
        self.assertIn('Remove 1', self.selection.preview(AWARD, BEFORE))
        self.assertIn('Removed 1', self.selection.apply(AWARD, BEFORE, True))
