"""Owned anonymous pipe creation; one fixed synthetic child; no model or external I/O."""
import errno
import os
import subprocess
from hashlib import sha256
from time import monotonic, sleep
import sys
import unittest
from unittest.mock import patch

from nexus_exchange import ollama_stage_pipe as pipe


@unittest.skipUnless(os.name == 'posix' or (os.name == 'nt' and sys.version_info >= (3, 12)),
                     'nonblocking pipe runtime required')
class OwnedPipeFactoryTests(unittest.TestCase):
    def test_factory_produces_private_binary_nonblocking_endpoints(self):
        reader, writer = pipe._create_owned_pipe_pair()
        self.addCleanup(reader.close)
        self.addCleanup(writer.close)
        for endpoint in (reader, writer):
            self.assertIs(os.get_blocking(endpoint._fd), False)
            self.assertIs(os.get_inheritable(endpoint._fd), False)
        data = b'a\x00\x1a\xff\r\n'
        self.assertIsNone(reader.read_chunk(1))
        self.assertEqual(writer.write_chunk(data), len(data))
        self.assertEqual(reader.read_chunk(4096), data)
        writer.close()
        self.assertEqual(reader.read_chunk(1), b'')

    def test_fixed_child_receives_binary_payload_and_eof(self):
        # Test-only launch: the child gets only stdin and null stdout/stderr;
        # this exercises cross-process pipe delivery, NOT job containment.
        child = """import os, sys, hashlib, time
if os.name == 'nt':
    import msvcrt
    msvcrt.setmode(0, os.O_BINARY)
os.set_blocking(0, False)
expected, size = sys.argv[1], int(sys.argv[2])
end = time.monotonic() + 10
seen = 0
h = hashlib.sha256()
while time.monotonic() < end:
    try:
        data = os.read(0, 4096)
    except BlockingIOError:
        time.sleep(0.005)
        continue
    if not data:
        sys.exit(0 if seen == size and h.hexdigest() == expected else 2)
    seen += len(data)
    if seen > size:
        sys.exit(3)
    h.update(data)
sys.exit(4)
"""
        reader, writer = pipe._create_owned_pipe_pair()
        self.addCleanup(reader.close)
        self.addCleanup(writer.close)
        data = bytes(range(256)) * 256
        env = {'SystemRoot': os.environ['SystemRoot']} if os.name == 'nt' else {}
        process = subprocess.Popen([sys.executable, '-I', '-S', '-c', child,
                                    sha256(data).hexdigest(), str(len(data))],
                                   stdin=reader._fd, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, close_fds=True, env=env)
        try:
            reader.close()
            offset = 0
            end = monotonic() + 5
            while offset < len(data):
                self.assertLess(monotonic(), end, 'fixture send deadline exceeded')
                count = writer.write_chunk(data[offset:offset + 4096])
                if count is None:
                    sleep(0.005)
                else:
                    offset += count
            writer.close()
            self.assertEqual(process.wait(timeout=10), 0)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)

    def test_setup_failure_closes_both_original_descriptors(self):
        r, w = os.pipe()
        set_blocking = os.set_blocking
        def configure(fd, state):
            if fd == w:
                raise OSError(errno.EIO, 'private setup detail')
            set_blocking(fd, state)
        with patch.object(pipe.os, 'pipe', return_value=(r, w)), \
             patch.object(pipe.os, 'set_blocking', side_effect=configure):
            with self.assertRaisesRegex(PermissionError, '^owned pipe setup denied$'):
                pipe._create_owned_pipe_pair()
        for fd in (r, w):
            with self.assertRaises(OSError):
                os.fstat(fd)

    def test_second_endpoint_failure_closes_both_descriptors(self):
        r, w = os.pipe()
        original = pipe._OwnedPipeEndpoint
        def construct(fd, *, direction):
            if fd == w:
                raise PermissionError('private endpoint detail')
            return original(fd, direction=direction)
        with patch.object(pipe.os, 'pipe', return_value=(r, w)), \
             patch.object(pipe, '_OwnedPipeEndpoint', side_effect=construct):
            with self.assertRaisesRegex(PermissionError, '^owned pipe setup denied$'):
                pipe._create_owned_pipe_pair()
        for fd in (r, w):
            with self.assertRaises(OSError):
                os.fstat(fd)

    def test_inheritable_descriptor_is_denied_not_repaired(self):
        r, w = os.pipe()
        os.set_inheritable(w, True)
        with patch.object(pipe.os, 'pipe', return_value=(r, w)), \
             patch.object(pipe.os, 'set_blocking') as configure:
            with self.assertRaises(PermissionError):
                pipe._create_owned_pipe_pair()
            configure.assert_not_called()
        for fd in (r, w):
            with self.assertRaises(OSError):
                os.fstat(fd)

    def test_ambiguous_close_still_attempts_other_end_once(self):
        r, w = os.pipe()
        close = os.close
        self.addCleanup(close, r)  # mocked first close leaves it open
        def fail_first(fd):
            if fd == r:
                raise OSError(errno.EIO, 'private close detail')
            close(fd)
        with patch.object(pipe.os, 'pipe', return_value=(r, w)), \
             patch.object(pipe.os, 'set_blocking', side_effect=OSError('private')), \
             patch.object(pipe.os, 'close', side_effect=fail_first) as closer:
            with self.assertRaisesRegex(PermissionError, '^owned pipe setup cleanup unconfirmed$'):
                pipe._create_owned_pipe_pair()
            self.assertEqual([c.args for c in closer.call_args_list], [(r,), (w,)])
        with self.assertRaises(OSError):
            os.fstat(w)

    def test_interrupt_cleans_up_before_propagating(self):
        r, w = os.pipe()
        with patch.object(pipe.os, 'pipe', return_value=(r, w)), \
             patch.object(pipe.os, 'set_blocking', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                pipe._create_owned_pipe_pair()
        for fd in (r, w):
            with self.assertRaises(OSError):
                os.fstat(fd)


class UnsupportedFactoryTests(unittest.TestCase):
    def test_unsupported_runtime_never_creates_pipe(self):
        with patch.object(pipe, '_supported', return_value=False), \
             patch.object(pipe.os, 'pipe') as create:
            with self.assertRaises(PermissionError):
                pipe._create_owned_pipe_pair()
            create.assert_not_called()

    def test_creation_failure_is_redacted(self):
        with patch.object(pipe, '_supported', return_value=True), \
             patch.object(pipe.os, 'pipe', side_effect=OSError('private creation detail')):
            with self.assertRaisesRegex(PermissionError, '^owned pipe setup denied$'):
                pipe._create_owned_pipe_pair()
