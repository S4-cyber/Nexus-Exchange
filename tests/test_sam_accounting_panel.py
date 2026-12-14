from unittest import TestCase
from unittest.mock import Mock, patch

from nexus_exchange.sam_accounting_panel import inspect_text, install, INITIAL, UNAVAILABLE


def snapshot(**changes):
    accounting = dict(as_of_utc_seconds=0, reservation_count=1, rolling_24h_count=1,
                      remaining_history_capacity=4095, open_state='CLAIMED',
                      cooldown_seconds=None, external_authority=False)
    accounting.update(changes)
    return dict(state='AUTHENTICATED_LOCAL', accounting=accounting,
                external_authority=False, dispatch_enabled=False)


class AccountingPanelTests(TestCase):
    def test_idle_snapshot_is_dated_and_non_authoritative(self):
        read = Mock(return_value=snapshot())
        text = inspect_text(read, lambda: False)
        self.assertIn('1970-01-01 00:00:00 UTC', text)
        self.assertIn('CLAIMED', text)
        self.assertIn('1 / 3', text)
        self.assertIn('No external execution', text)
        read.assert_called_once_with()

    def test_busy_or_unknown_never_reads(self):
        read = Mock()
        for state in (True, None, 0):
            self.assertIn('idle', inspect_text(read, lambda: state))
        read.assert_not_called()

    def test_absent_or_review_required_not_zero(self):
        for state in ('ABSENT_OR_LOST', 'REVIEW_REQUIRED'):
            view = dict(state=state, accounting=None, external_authority=False,
                        dispatch_enabled=False)
            text = inspect_text(lambda: view, lambda: False)
            self.assertNotIn('0 / 3', text)
            self.assertIn('No external execution', text)

    def test_bad_shape_or_injected_text_is_redacted(self):
        cases = [snapshot(open_state='private path'), snapshot(reservation_count=True),
                 snapshot(remaining_history_capacity=0), snapshot(rolling_24h_count=4),
                 snapshot(cooldown_seconds=0), snapshot(as_of_utc_seconds=-1),
                 snapshot(external_authority=True), dict(snapshot(), dispatch_enabled=True),
                 dict(snapshot(), secret='private path'), None]
        for view in cases:
            with self.subTest(view=view):
                self.assertEqual(inspect_text(lambda: view, lambda: False), UNAVAILABLE)

    def test_failed_read_does_not_retain_previous_success(self):
        read = Mock(side_effect=PermissionError('private path'))
        self.assertEqual(inspect_text(read, lambda: False), UNAVAILABLE)
        self.assertEqual(inspect_text(read, Mock(side_effect=RuntimeError('private path'))), UNAVAILABLE)

    def test_completed_snapshot_shows_cooldown(self):
        text = inspect_text(lambda: snapshot(open_state='NONE', cooldown_seconds=12), lambda: False)
        self.assertIn('12 seconds', text)

    def test_install_is_manual_and_replaces_stale_display(self):
        read = Mock(return_value=snapshot())
        busy = Mock(return_value=False)
        with patch('nexus_exchange.sam_accounting_panel.ttk') as ttk:
            label = ttk.Label.return_value
            install(Mock(), read, busy)
            read.assert_not_called()
            self.assertEqual(ttk.Label.call_args.kwargs['text'], INITIAL)
            click = ttk.Button.call_args.kwargs['command']
            click()
            self.assertIn('CLAIMED', label.configure.call_args.kwargs['text'])
            busy.return_value = True
            click()
            self.assertNotIn('CLAIMED', label.configure.call_args.kwargs['text'])
            read.assert_called_once_with()
