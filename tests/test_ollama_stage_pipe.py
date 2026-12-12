"""Owned local anonymous pipes only; no child, model, or external endpoint."""
import errno
import os
import sys
import tempfile
import unittest
from threading import Thread
from unittest.mock import patch

from nexus_exchange.ollama_stage_pipe import _OwnedPipeEndpoint


SUPPORTED = os.name != 'nt' or sys.version_info >= (3, 12)


@unittest.skipUnless(SUPPORTED, 'Windows pipe nonblocking support requires Python 3.12')
class OwnedPipeTests(unittest.TestCase):
    def setUp(self):
        self.r, self.w = os.pipe()
        self.owned = {self.r, self.w}
        self.addCleanup(self.cleanup)
        if os.name == 'nt':
            import msvcrt
            msvcrt.setmode(self.r, os.O_BINARY)
            msvcrt.setmode(self.w, os.O_BINARY)
        os.set_blocking(self.r, False)
        os.set_blocking(self.w, False)

    def cleanup(self):
        for fd in self.owned:
            os.close(fd)

    def endpoint(self, fd, direction, *, cleanup=True):
        endpoint = _OwnedPipeEndpoint(fd, direction=direction)
        self.owned.remove(fd)
        if cleanup:
            self.addCleanup(endpoint.close)
        return endpoint

    def test_empty_data_and_eof_are_distinct(self):
        reader = self.endpoint(self.r, 'read')
        writer = self.endpoint(self.w, 'write')
        self.assertIsNone(reader.read_chunk(4096))
        self.assertEqual(writer.write_chunk(b'a\x00\x1a\xff\r\n'), 6)
        self.assertEqual(reader.read_chunk(4096), b'a\x00\x1a\xff\r\n')
        self.assertIsNone(writer.close())
        self.assertEqual(reader.read_chunk(4096), b'')
        with self.assertRaises(PermissionError):
            reader.read_chunk(1)
        with self.assertRaises(PermissionError):
            writer.write_chunk(b'x')

    def test_backpressure_is_not_success_and_resumes(self):
        reader = self.endpoint(self.r, 'read')
        writer = self.endpoint(self.w, 'write')
        total = 0
        for _ in range(1024):
            count = writer.write_chunk(b'x'*4096)
            if count is None:
                break
            total += count
        else:
            self.fail('owned pipe never reported backpressure within 4 MiB')
        self.assertGreater(total, 0)
        # Drain all confirmed bytes; no duplicate bytes or premature EOF.
        drained = 0
        while drained < total:
            part = reader.read_chunk(4096)
            self.assertIsInstance(part, bytes)
            self.assertTrue(part)
            self.assertEqual(part, b'x'*len(part))
            drained += len(part)
        self.assertEqual(drained, total)
        self.assertIsNone(reader.read_chunk(1))
        self.assertEqual(writer.write_chunk(b'y'), 1)
        self.assertEqual(reader.read_chunk(1), b'y')

    def test_blocking_and_inheritable_descriptors_denied_without_close(self):
        os.set_blocking(self.r, True)
        with self.assertRaises(PermissionError):
            _OwnedPipeEndpoint(self.r, direction='read')
        self.assertTrue(os.get_blocking(self.r))
        os.set_blocking(self.r, False)
        os.set_inheritable(self.r, True)
        with self.assertRaises(PermissionError):
            _OwnedPipeEndpoint(self.r, direction='read')
        self.assertTrue(os.get_inheritable(self.r))
        os.set_inheritable(self.r, False)
        self.endpoint(self.r, 'read')

    def test_regular_file_and_invalid_inputs_denied(self):
        with tempfile.TemporaryFile() as handle:
            with self.assertRaises(PermissionError):
                _OwnedPipeEndpoint(handle.fileno(), direction='read')
            handle.write(b'owned')
        for fd, direction in ((True, 'read'), (-1, 'read'), (self.r, 'other')):
            with self.subTest(fd=fd, direction=direction), self.assertRaises(ValueError):
                _OwnedPipeEndpoint(fd, direction=direction)

    def test_direction_chunk_bounds_and_foreign_thread(self):
        writer = self.endpoint(self.w, 'write')
        reader = self.endpoint(self.r, 'read')
        for value in (b'', b'x'*4097, bytearray(b'x')):
            with self.assertRaises(ValueError):
                writer.write_chunk(value)
        for value in (True, 0, 4097):
            with self.assertRaises(ValueError):
                reader.read_chunk(value)
        with self.assertRaises(PermissionError):
            writer.read_chunk(1)
        with self.assertRaises(PermissionError):
            reader.write_chunk(b'x')
        denials = []
        def foreign():
            for call in (lambda: writer.write_chunk(b'x'), writer.close,
                         lambda: reader.read_chunk(1)):
                try:
                    call()
                except PermissionError:
                    denials.append(True)
        thread = Thread(target=foreign)
        thread.start(); thread.join()
        self.assertEqual(denials, [True]*3)
        self.assertIsNone(reader.read_chunk(1))
        self.assertEqual(writer.write_chunk(b'z'), 1)

    def test_mode_drift_poisoned_even_if_restored(self):
        writer = self.endpoint(self.w, 'write')
        os.set_blocking(self.w, True)
        with self.assertRaises(PermissionError), patch('nexus_exchange.ollama_stage_pipe.os.write') as native:
            writer.write_chunk(b'x')
        native.assert_not_called()
        os.set_blocking(self.w, False)
        with self.assertRaises(PermissionError):
            writer.write_chunk(b'x')

    def test_ambiguous_write_not_retried_and_error_redacted(self):
        writer = self.endpoint(self.w, 'write')
        with patch('nexus_exchange.ollama_stage_pipe.os.write', side_effect=OSError(errno.EIO, 'private')) as native:
            with self.assertRaises(PermissionError) as caught:
                writer.write_chunk(b'x')
            self.assertNotIn('private', str(caught.exception))
            with self.assertRaises(PermissionError):
                writer.write_chunk(b'x')
            native.assert_called_once()

    def test_ambiguous_close_consumed_without_reclosing_fd(self):
        writer = self.endpoint(self.w, 'write', cleanup=False)
        # The mock cannot actually close it, so the fixture retains cleanup.
        self.addCleanup(os.close, self.w)
        with patch('nexus_exchange.ollama_stage_pipe.os.close', side_effect=OSError(errno.EIO, 'private')) as native:
            with self.assertRaises(PermissionError):
                writer.close()
            # Never close a potentially recycled fd on a second attempt.
            with self.assertRaises(PermissionError):
                writer.close()
            native.assert_called_once_with(self.w)


    def test_reentrant_close_denied_and_invalid_count_is_terminal(self):
        writer = self.endpoint(self.w, 'write')
        def invalid(fd, chunk):
            with self.assertRaises(PermissionError):
                writer.close()
            return 0
        with patch('nexus_exchange.ollama_stage_pipe.os.write', side_effect=invalid) as native:
            with self.assertRaises(PermissionError):
                writer.write_chunk(b'x')
            with self.assertRaises(PermissionError):
                writer.write_chunk(b'x')
            native.assert_called_once()


class UnsupportedPipeTests(unittest.TestCase):
    def test_unsupported_runtime_does_not_touch_descriptor(self):
        with patch('nexus_exchange.ollama_stage_pipe._supported', return_value=False), \
             patch('nexus_exchange.ollama_stage_pipe.os.fstat') as probe:
            with self.assertRaises(PermissionError):
                _OwnedPipeEndpoint(100, direction='write')
            probe.assert_not_called()
