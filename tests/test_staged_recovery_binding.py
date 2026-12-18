"""Verify composition without opening handles or invoking a model."""
import unittest
from hashlib import sha256
from unittest.mock import Mock, patch

from nexus_exchange import ollama_staging as staging
from nexus_exchange import windows_worker_reservation as binding


class StagedRecoveryBindingTests(unittest.TestCase):
    def setUp(self):
        self.ticket = dict(plan_id='a'*64, reservation_id='b'*64,
                           request_sha256='c'*64, attempt=1)
        self.body = b'owned synthetic request'
        self.pin = sha256(self.body).hexdigest()
        self.frame = staging._frame(staging._ticket_prefix(self.ticket), self.body, self.pin)
        self.runner, self.latch, self.inspect = Mock(), Mock(), Mock()
        self.opts = dict(marker_db=object(), store=object(), ticket=self.ticket,
                         halt_check=Mock(), frame=self.frame, expected_body_sha256=self.pin,
                         write_chunk=Mock(), close_writer=Mock(), job=object())
        generic = patch.object(binding, '_bind_claimed_member', return_value=(self.runner, self.latch))
        recovery = patch.object(binding, '_bind_claimed_member_with_recovery',
                                return_value=(self.runner, self.latch, self.inspect))
        self.generic, self.recovery = generic.start(), recovery.start()
        self.addCleanup(generic.stop)
        self.addCleanup(recovery.stop)

    def bind(self, **changes):
        return binding._bind_staged_claimed_member(**dict(self.opts, **changes))

    def test_recovery_returns_inspection_for_same_staged_runner(self):
        self.assertEqual(self.bind(with_recovery=True), (self.runner, self.latch, self.inspect))
        self.generic.assert_not_called()
        self.recovery.assert_called_once_with(marker_db=self.opts['marker_db'], store=self.opts['store'],
            ticket=self.ticket, halt_check=self.opts['halt_check'], prepared_body=self.body, job=self.opts['job'])
        pinned = self.recovery.call_args.kwargs['ticket']
        self.assertIsNot(pinned, self.ticket)
        self.runner._attach_staged_send.assert_called_once_with(frame=self.frame, ticket=pinned,
            expected_body_sha256=self.pin, write_chunk=self.opts['write_chunk'],
            close_writer=self.opts['close_writer'], timeout_ms=5000)
        self.inspect.assert_not_called()

    def test_default_compatibility(self):
        self.assertEqual(self.bind(), (self.runner, self.latch))
        self.generic.assert_called_once()
        self.recovery.assert_not_called()
        self.runner._attach_staged_send.assert_called_once()

    def test_invalid_selection_denied_before_binding(self):
        for flag in (None, 0, 1, 'true'):
            with self.subTest(flag=flag), self.assertRaises(TypeError):
                self.bind(with_recovery=flag)
        self.generic.assert_not_called()
        self.recovery.assert_not_called()

    def test_invalid_frame_denied_before_recovery_binding(self):
        with self.assertRaises(ValueError):
            self.bind(with_recovery=True, frame=self.frame+b'x')
        self.generic.assert_not_called()
        self.recovery.assert_not_called()

    def test_attachment_failure_does_not_return_recovery(self):
        self.runner._attach_staged_send.side_effect = RuntimeError('fixture failure')
        with self.assertRaises(RuntimeError):
            self.bind(with_recovery=True)
        self.recovery.assert_called_once()
        self.inspect.assert_not_called()
