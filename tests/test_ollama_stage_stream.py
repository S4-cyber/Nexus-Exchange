"""Owned synthetic stream fixtures; no model, network or commercial action."""
import os
import unittest
from hashlib import sha256
from unittest.mock import Mock, patch

from nexus_exchange import ollama_staging as staging
from nexus_exchange import ollama_stage_stream as stream


class StageStreamTests(unittest.TestCase):
    def setUp(self):
        self.ticket = dict(plan_id='a'*64, reservation_id='b'*64,
                           request_sha256='c'*64, attempt=1)
        self.body = b'owned synthetic staging body'
        self.pin = sha256(self.body).hexdigest()
        self.frame = staging._frame(staging._ticket_prefix(self.ticket), self.body, self.pin)
        self.halt = Mock(return_value=False)

    def receive(self, read, **changes):
        opts = dict(halt_check=self.halt, timeout_ms=1000)
        return stream.receive_staged_generate(read, self.ticket, self.pin, **dict(opts, **changes))

    def test_fragmented_read_and_would_block_until_eof(self):
        read = Mock(side_effect=[None, self.frame[:1], self.frame[1:73], None, self.frame[73:], b''])
        self.assertEqual(self.receive(read), self.body)
        self.assertEqual(read.call_count, 6)
        self.assertTrue(all(1 <= c.args[0] <= 4096 for c in read.call_args_list))

    def test_preflight_denies_bad_ticket_pin_budget_or_halt_before_read(self):
        read = Mock()
        for budget in (0, True, 5001):
            with self.subTest(budget=budget), self.assertRaises(ValueError):
                self.receive(read, timeout_ms=budget)
        self.ticket['attempt'] = True
        with self.assertRaises(ValueError):
            self.receive(read)
        self.ticket['attempt'] = 1
        self.pin = 'invalid'
        with self.assertRaises(ValueError):
            self.receive(read)
        self.pin = sha256(self.body).hexdigest()
        for halt in (True, None, 0):
            self.halt.return_value = halt
            with self.subTest(halt=halt), self.assertRaises(PermissionError):
                self.receive(read)
        read.assert_not_called()

    def test_complete_frame_without_eof_times_out(self):
        clock = [0]
        def read(_):
            if clock[0] == 0:
                clock[0] = 1
                return self.frame
            clock[0] += 1_000_000
            return None
        with patch.object(stream, 'monotonic_ns', side_effect=lambda: clock[0]), \
             patch.object(stream, 'sleep'), self.assertRaises(TimeoutError):
            self.receive(read, timeout_ms=2)

    def test_halt_or_expiry_during_final_read_denies_body(self):
        reader = Mock(side_effect=[self.frame, b''])
        def halt_on_eof(size):
            data = reader(size)
            if data == b'':
                self.halt.return_value = True
            return data
        with self.assertRaises(PermissionError):
            self.receive(halt_on_eof)
        self.halt.return_value = False
        clock = [0]
        def expire_on_eof(size):
            data = reader(size)
            if data == b'':
                clock[0] = 1_000_000
            return data
        reader.side_effect = [self.frame, b'']
        with patch.object(stream, 'monotonic_ns', side_effect=lambda: clock[0]), \
             self.assertRaises(TimeoutError):
            self.receive(expire_on_eof, timeout_ms=1)

    def test_truncation_extension_and_invalid_chunk_denied(self):
        for parts in ([self.frame[:-1], b''], [self.frame, b'x', b''],
                      [b''], [bytearray(self.frame)], [False], [b'x'*4097]):
            with self.subTest(parts=len(parts)), self.assertRaises(ValueError):
                self.receive(Mock(side_effect=parts))

    def test_read_failure_is_not_retried_or_reported_verbatim(self):
        read = Mock(side_effect=OSError('synthetic secret'))
        with self.assertRaisesRegex(PermissionError, '^staged stream read failed$'):
            self.receive(read)
        read.assert_called_once()

    def test_clock_regression_denies_before_read(self):
        read = Mock()
        with patch.object(stream, 'monotonic_ns', side_effect=[10, 9]), \
             self.assertRaises(PermissionError):
            self.receive(read)
        read.assert_not_called()

    def test_ticket_snapshot_not_replaced_by_callback(self):
        chunks = iter([self.frame, b''])
        def read(_):
            self.ticket['reservation_id'] = 'e'*64
            return next(chunks)
        self.assertEqual(self.receive(read), self.body)

    def test_exact_maximum_frame_and_one_extra_byte(self):
        body = b'x'*staging.MAX_GENERATE_BYTES
        self.pin = sha256(body).hexdigest()
        frame = staging._frame(staging._ticket_prefix(self.ticket), body, self.pin)
        def reader(raw):
            cursor = 0
            def read(limit):
                nonlocal cursor
                chunk = raw[cursor:cursor+limit]
                cursor += len(chunk)
                return chunk
            return read
        self.assertEqual(self.receive(reader(frame)), body)
        with self.assertRaises(ValueError):
            self.receive(reader(frame+b'x'))

    def test_owned_pipe_delivers_exact_frame_and_eof(self):
        # Preload < 512 bytes and close the only writer before reading, so
        # this fixture never blocks on a live process or an untrusted pipe.
        for payload, expected in ((self.frame, self.body), (self.frame+b'x', None)):
            with self.subTest(valid=expected is not None):
                read_fd, write_fd = os.pipe()
                try:
                    try:
                        self.assertLess(len(payload), 512)
                        self.assertEqual(os.write(write_fd, payload), len(payload))
                    finally:
                        os.close(write_fd)
                    read = lambda limit: os.read(read_fd, min(11, limit))
                    if expected is None:
                        with self.assertRaises(ValueError):
                            self.receive(read)
                    else:
                        self.assertEqual(self.receive(read), expected)
                finally:
                    os.close(read_fd)
