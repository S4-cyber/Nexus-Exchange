"""Join the exact staged sender to one owned worker lifecycle; no model calls."""
import os
import unittest
from hashlib import sha256
from threading import Thread
from unittest.mock import Mock, patch

from nexus_exchange import ollama_staging as staging
from nexus_exchange.ollama_stage_stream import receive_staged_generate
from nexus_exchange.windows_worker_cancel import _CancellationLatch
from nexus_exchange.windows_worker_run import _BoundWorkerRun, WorkerRunDenied


class WorkerStageTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.ticket = dict(plan_id='a'*64, reservation_id='b'*64,
                           request_sha256='c'*64, attempt=1)
        self.body = b'owned fixture body'
        self.pin = sha256(self.body).hexdigest()
        self.frame = staging._frame(staging._ticket_prefix(self.ticket), self.body, self.pin)
        self.latch = _CancellationLatch(lambda: False)
        self.job = Mock()
        self.job.terminate.side_effect = lambda: self.events.append('terminate')
        self.job.wait_empty.side_effect = lambda *_a, **_kw: self.events.append('drain')
        self.launch = Mock(side_effect=lambda **_kw: self.events.append('resume'))
        self.exited = Mock(return_value=True)
        self.write = Mock(side_effect=self.write_chunk)
        self.close = Mock(side_effect=lambda: self.events.append('eof'))
        self.runner = _BoundWorkerRun(job=self.job, launch=self.launch,
            observe=lambda: True, exited=self.exited, latch=self.latch, timeout_ms=1000)

    def write_chunk(self, chunk):
        self.events.append('write')
        return len(chunk)

    def attach(self, **changes):
        opts = dict(frame=self.frame, ticket=self.ticket, expected_body_sha256=self.pin,
                    write_chunk=self.write, close_writer=self.close, timeout_ms=1000)
        self.runner._attach_staged_send(**dict(opts, **changes))

    def test_send_after_resume_before_poll_and_cleanup(self):
        self.attach()
        self.ticket['request_sha256'] = 'f'*64
        self.assertEqual(self.runner.run(approved=True), 'EXIT_OBSERVED')
        self.assertEqual(self.events, ['resume', 'write', 'eof', 'terminate', 'drain'])
        self.write.assert_called_once_with(self.frame)
        self.runner._require_drained()
        with self.assertRaises(WorkerRunDenied):
            self.runner.run(approved=True)

    def test_invalid_frame_does_not_attach(self):
        with self.assertRaises(ValueError):
            self.attach(frame=self.frame+b'x')
        self.attach()
        with self.assertRaises(WorkerRunDenied):
            self.attach()
        self.write.assert_not_called()

    def test_prelaunch_cancel_never_transfers(self):
        self.attach()
        self.latch.request()
        self.assertEqual(self.runner.run(approved=True), 'CANCELLED')
        self.assertEqual(self.events, ['terminate', 'drain'])
        self.write.assert_not_called()
        self.close.assert_not_called()
        self.assertIsNone(self.runner._staged_send)

    def test_failed_resume_never_transfers(self):
        self.attach()
        self.launch.side_effect = OSError('private error')
        with self.assertRaisesRegex(WorkerRunDenied, 'WORKER_RUN_FAILED'):
            self.runner.run(approved=True)
        self.write.assert_not_called()
        self.close.assert_not_called()
        self.assertEqual(self.events, ['terminate', 'drain'])

    def test_halt_during_transfer_prevents_eof_and_drains(self):
        def write(chunk):
            self.latch.request()
            return len(chunk)
        self.write.side_effect = write
        self.attach()
        with self.assertRaisesRegex(WorkerRunDenied, 'WORKER_RUN_FAILED'):
            self.runner.run(approved=True)
        self.close.assert_not_called()
        self.exited.assert_not_called()
        self.assertEqual(self.events, ['resume', 'terminate', 'drain'])
        self.runner._require_drained()

    def test_runtime_deadline_enforced_inside_send(self):
        clock = [0]
        def write(chunk):
            clock[0] = 1_000_000_000
            return len(chunk)
        self.write.side_effect = write
        self.attach()
        with patch('nexus_exchange.windows_worker_run.monotonic_ns', side_effect=lambda: clock[0]):
            with self.assertRaisesRegex(WorkerRunDenied, 'WORKER_RUN_FAILED'):
                self.runner.run(approved=True)
        self.close.assert_not_called()
        self.exited.assert_not_called()
        self.runner._require_drained()

    def test_ambiguous_write_denies_no_repeat(self):
        self.write.side_effect = OSError('private text')
        self.attach()
        with self.assertRaisesRegex(WorkerRunDenied, 'WORKER_RUN_FAILED') as error:
            self.runner.run(approved=True)
        self.assertNotIn('private text', str(error.exception))
        with self.assertRaises(WorkerRunDenied):
            self.runner.run(approved=True)
        self.write.assert_called_once()
        self.close.assert_not_called()
        self.runner._require_drained()

    def test_foreign_attach_denied_without_consuming_slot(self):
        errors = []
        def other():
            try:
                self.attach()
            except WorkerRunDenied:
                errors.append('denied')
        thread = Thread(target=other)
        thread.start(); thread.join()
        self.assertEqual(errors, ['denied'])
        self.attach()
        self.assertEqual(self.runner.run(approved=True), 'EXIT_OBSERVED')

    def test_owned_small_pipe_delivers_exact_frame(self):
        read_fd, write_fd = os.pipe()
        opened = [True]
        def close():
            os.close(write_fd)
            opened[0] = False
        try:
            self.assertLess(len(self.frame), 512)
            self.attach(write_chunk=lambda chunk: os.write(write_fd, chunk), close_writer=close)
            self.assertEqual(self.runner.run(approved=True), 'EXIT_OBSERVED')
            self.assertEqual(receive_staged_generate(lambda n: os.read(read_fd, n),
                self.ticket, self.pin, halt_check=lambda: False), self.body)
        finally:
            if opened[0]:
                os.close(write_fd)
            os.close(read_fd)

    def test_unapproved_never_transfers(self):
        self.attach()
        with self.assertRaisesRegex(WorkerRunDenied, 'WORKER_CONSENT_REQUIRED'):
            self.runner.run(approved=1)
        self.launch.assert_not_called()
        self.write.assert_not_called()
        self.close.assert_not_called()
        self.assertEqual(self.events, ['terminate', 'drain'])

    def test_close_failure_drains_and_denies_success(self):
        self.attach()
        self.close.side_effect = OSError('private text')
        with self.assertRaisesRegex(WorkerRunDenied, 'WORKER_RUN_FAILED'):
            self.runner.run(approved=True)
        self.close.assert_called_once()
        self.exited.assert_not_called()
        self.runner._require_drained()

    def test_cancel_after_resume_never_transfers(self):
        self.attach()
        self.launch.side_effect = lambda **_kw: self.latch.request()
        self.assertEqual(self.runner.run(approved=True), 'CANCELLED')
        self.write.assert_not_called()
        self.close.assert_not_called()
        self.runner._require_drained()

    def test_owned_nonblocking_pipe_adapter_joined_to_staged_worker(self):
        from nexus_exchange.ollama_stage_pipe import _OwnedPipeEndpoint, _supported
        if not _supported():
            self.skipTest('Windows pipe nonblocking support requires Python 3.12')
        read_fd, write_fd = os.pipe()
        remaining = {read_fd, write_fd}
        self.addCleanup(lambda: [os.close(fd) for fd in remaining])
        if os.name == 'nt':
            import msvcrt
            msvcrt.setmode(read_fd, os.O_BINARY)
            msvcrt.setmode(write_fd, os.O_BINARY)
        os.set_blocking(read_fd, False)
        os.set_blocking(write_fd, False)
        reader = _OwnedPipeEndpoint(read_fd, direction='read')
        remaining.remove(read_fd)
        self.addCleanup(reader.close)
        writer = _OwnedPipeEndpoint(write_fd, direction='write')
        remaining.remove(write_fd)
        self.addCleanup(writer.close)
        self.assertIsNone(reader.read_chunk(1))
        self.assertLess(len(self.frame), 512)
        self.attach(write_chunk=writer.write_chunk, close_writer=writer.close)
        self.assertEqual(self.runner.run(approved=True), 'EXIT_OBSERVED')
        self.assertEqual(receive_staged_generate(reader.read_chunk, self.ticket,
            self.pin, halt_check=lambda: False), self.body)
        self.runner._require_drained()
