"""Owned synthetic streams only: no process creation or model dispatch."""
import os
import unittest
from hashlib import sha256
from threading import Thread
from unittest.mock import Mock, patch

from nexus_exchange import ollama_stage_send as send
from nexus_exchange import ollama_staging as staging
from nexus_exchange.ollama_stage_stream import receive_staged_generate


class StageSendTests(unittest.TestCase):
    def setUp(self):
        self.ticket = dict(plan_id='a'*64, reservation_id='b'*64,
                           request_sha256='c'*64, attempt=1)
        self.body = b'owned synthetic body'
        self.pin = sha256(self.body).hexdigest()
        self.frame = staging._frame(staging._ticket_prefix(self.ticket), self.body, self.pin)
        self.halt = Mock(return_value=False)
        self.write = Mock(side_effect=len)
        self.close = Mock(return_value=None)

    def bind(self, **changes):
        opts = dict(frame=self.frame, ticket=self.ticket, expected_body_sha256=self.pin,
                    write_chunk=self.write, close_writer=self.close,
                    halt_check=self.halt, timeout_ms=1000)
        return send._StagedSender(**dict(opts, **changes))

    def test_partial_write_and_would_block_send_exact_bytes_once(self):
        accepted = bytearray()
        calls = []
        def write(chunk):
            calls.append(len(chunk))
            if len(calls) == 1:
                return None
            count = min(7, len(chunk))
            accepted.extend(chunk[:count])
            return count
        sender = self.bind(write_chunk=write)
        sender.send(approved=True)
        self.assertEqual(bytes(accepted), self.frame)
        self.close.assert_called_once_with()
        self.assertTrue(all(1 <= n <= 4096 for n in calls))
        with self.assertRaises(PermissionError):
            sender.send(approved=True)

    def test_invalid_frame_pin_and_budget_denied_without_io(self):
        for changes in (dict(frame=self.frame+b'x'), dict(expected_body_sha256='f'*64),
                        dict(ticket=dict(self.ticket, attempt=True)), dict(timeout_ms=True),
                        dict(timeout_ms=5001), dict(close_writer=None)):
            with self.subTest(changes=list(changes)), self.assertRaises((ValueError, TypeError)):
                self.bind(**changes)
        self.write.assert_not_called()
        self.close.assert_not_called()

    def test_consent_or_halt_denies_and_consumes_sender(self):
        for approved, halted in ((False, False), (1, False), (True, None), (True, True)):
            with self.subTest(approved=approved, halted=halted):
                self.halt.return_value = halted
                sender = self.bind()
                with self.assertRaises(PermissionError):
                    sender.send(approved=approved)
                self.halt.return_value = False
                with self.assertRaises(PermissionError):
                    sender.send(approved=True)
        self.write.assert_not_called()
        self.close.assert_not_called()

    def test_invalid_write_count_or_error_never_closes_or_retries(self):
        for result in (False, 0, -1, len(self.frame)+1, b'bad', OSError('private text')):
            with self.subTest(result=type(result)):
                write = Mock(side_effect=[result])
                sender = self.bind(write_chunk=write)
                with self.assertRaises((ValueError, PermissionError)) as error:
                    sender.send(approved=True)
                self.assertNotIn('private text', str(error.exception))
                with self.assertRaises(PermissionError):
                    sender.send(approved=True)
                write.assert_called_once()
        self.close.assert_not_called()

    def test_halt_during_last_write_prevents_success_eof(self):
        def write(chunk):
            self.halt.return_value = True
            return len(chunk)
        with self.assertRaises(PermissionError):
            self.bind(write_chunk=write).send(approved=True)
        self.close.assert_not_called()

    def test_deadline_and_clock_regression_prevent_eof(self):
        clock = [0]
        def write(_):
            clock[0] += 1_000_000
            return None
        with patch.object(send, 'monotonic_ns', side_effect=lambda: clock[0]), \
             patch.object(send, 'sleep'), self.assertRaises(TimeoutError):
            self.bind(write_chunk=write, timeout_ms=2).send(approved=True)
        with patch.object(send, 'monotonic_ns', side_effect=[10, 9]), \
             self.assertRaises(PermissionError):
            self.bind().send(approved=True)
        self.write.assert_not_called()
        self.close.assert_not_called()

    def test_close_error_invalid_result_or_halt_after_close_is_terminal(self):
        for callback in (Mock(side_effect=OSError('private text')), Mock(return_value=False)):
            sender = self.bind(close_writer=callback)
            with self.assertRaises(PermissionError) as error:
                sender.send(approved=True)
            self.assertNotIn('private text', str(error.exception))
            with self.assertRaises(PermissionError):
                sender.send(approved=True)
            callback.assert_called_once_with()
        def close():
            self.halt.return_value = True
        with self.assertRaises(PermissionError):
            self.bind(close_writer=close).send(approved=True)

    def test_foreign_thread_and_reentrant_send_denied(self):
        sender = self.bind()
        errors = []
        def foreign():
            try:
                sender.send(approved=True)
            except PermissionError:
                errors.append('denied')
        thread = Thread(target=foreign)
        thread.start(); thread.join()
        self.assertEqual(errors, ['denied'])
        self.write.assert_not_called()
        def write(chunk):
            with self.assertRaises(PermissionError):
                sender.send(approved=True)
            return len(chunk)
        self.write.side_effect = write
        sender.send(approved=True)
        self.close.assert_called_once_with()

    def test_maximum_frame_bounded_writes_and_ticket_snapshot(self):
        body = b'x'*staging.MAX_GENERATE_BYTES
        pin = sha256(body).hexdigest()
        frame = staging._frame(staging._ticket_prefix(self.ticket), body, pin)
        sender = self.bind(frame=frame, expected_body_sha256=pin)
        self.ticket['reservation_id'] = 'f'*64
        sender.send(approved=True)
        self.assertEqual(b''.join(c.args[0] for c in self.write.call_args_list), frame)
        self.assertTrue(all(len(c.args[0]) <= 4096 for c in self.write.call_args_list))

    def test_real_owned_small_pipe_round_trip(self):
        read_fd, write_fd = os.pipe()
        opened = [True]
        def close():
            os.close(write_fd)
            opened[0] = False
        try:
            self.assertLess(len(self.frame), 512)
            self.bind(write_chunk=lambda chunk: os.write(write_fd, chunk),
                      close_writer=close).send(approved=True)
            self.assertEqual(receive_staged_generate(lambda n: os.read(read_fd, min(n, 11)),
                self.ticket, self.pin, halt_check=lambda: False), self.body)
        finally:
            if opened[0]:
                os.close(write_fd)
            os.close(read_fd)
