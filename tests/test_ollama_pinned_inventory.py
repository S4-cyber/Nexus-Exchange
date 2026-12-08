import io
import json
import socket
import unittest
from time import monotonic_ns
from unittest.mock import Mock

from nexus_exchange.advisory_fixture_transcript import FIXTURE_MODEL_SHA256
from nexus_exchange.ollama_connected_inventory import inspect_connected_inventory


MODEL = 'qwen3:4b'
PIN = 'a' * 64
REQUEST = (b'GET /api/tags HTTP/1.1\r\nHost: 127.0.0.1:11434\r\n'
           b'Accept: application/json\r\nAccept-Encoding: identity\r\n'
           b'Connection: close\r\n\r\n')


def inventory(*digests):
    return json.dumps({'models': [dict(name=MODEL, model=MODEL, digest=d)
                                  for d in digests]}).encode('ascii')


def response(body):
    return (b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: '
            + str(len(body)).encode('ascii') + b'\r\n\r\n' + body)


class PinnedInventoryTests(unittest.TestCase):
    def inspect(self, stream, **kwargs):
        options = dict(expected_model=MODEL, expected_sha256=PIN, approved=True,
                       halt_check=lambda: False, deadline_ns=monotonic_ns()+2_000_000_000)
        return inspect_connected_inventory(stream, **dict(options, **kwargs))

    def test_invalid_pin_never_reads_or_writes_and_closes(self):
        for options in (dict(expected_model='other'), dict(expected_sha256='a'*12),
                        dict(expected_sha256='0'*64), dict(expected_sha256=FIXTURE_MODEL_SHA256),
                        dict(expected_sha256=None)):
            stream = Mock()
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.inspect(stream, **options)
            stream.getpeername.assert_not_called()
            stream.send.assert_not_called()
            stream.recv.assert_not_called()
            stream.close.assert_called_once()

    def test_invalid_pin_close_failure_is_denial(self):
        stream = Mock()
        stream.close.side_effect = OSError('private')
        with self.assertRaisesRegex(PermissionError, '^inventory stream close unconfirmed$'):
            self.inspect(stream, expected_sha256='short')
        stream.send.assert_not_called()

    def test_pin_match_is_required_even_without_socket_fixture(self):
        for body, valid in ((inventory(PIN), True), (inventory('b'*64), False),
                            (inventory(PIN, PIN), False), (b'{"models":[],"models":[]}', False)):
            with self.subTest(body=body):
                stream = Mock()
                stream.getpeername.return_value = ('127.0.0.1', 11434)
                stream.getsockname.return_value = ('127.0.0.1', 40000)
                stream.send.side_effect = len
                stream.recv.side_effect = io.BytesIO(response(body)).read
                if valid:
                    self.assertEqual(self.inspect(stream), body)
                else:
                    with self.assertRaises(ValueError):
                        self.inspect(stream)
                stream.send.assert_called_once_with(REQUEST)
                stream.close.assert_called_once()

    def test_owned_tcp_inventory_and_rejection(self):
        # Never contact an existing service. Connect only after this test has
        # exclusively bound and listened at the fixed endpoint. An occupied
        # endpoint is a visible test skip, not a successful socket test.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                # Allow our prior fixture's TIME_WAIT sockets, not a live listener.
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                listener.bind(('127.0.0.1', 11434))
            except OSError as exc:
                self.skipTest('owned loopback fixture cannot bind: '+type(exc).__name__)
            listener.listen(1)
            listener.settimeout(2)
            for body, valid in ((inventory(PIN), True), (inventory('b'*64), False),
                                (inventory(PIN, PIN), False), (b'{"models":[],"models":[]}', False)):
                with self.subTest(body=body), socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
                    client.settimeout(2)
                    client.connect(listener.getsockname())
                    peer, _ = listener.accept()
                    with peer:
                        peer.settimeout(2)
                        peer.sendall(response(body))
                        peer.shutdown(socket.SHUT_WR)
                        if valid:
                            self.assertEqual(self.inspect(client), body)
                        else:
                            with self.assertRaises(ValueError):
                                self.inspect(client)
                        self.assertEqual(client.fileno(), -1)
                        sent = bytearray()
                        while len(sent) <= len(REQUEST):
                            chunk = peer.recv(len(REQUEST)+1-len(sent))
                            if not chunk:
                                break
                            sent.extend(chunk)
                        self.assertEqual(sent, REQUEST)
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
                client.settimeout(2)
                client.connect(listener.getsockname())
                peer, _ = listener.accept()
                with peer:
                    # Valid framed body, but no EOF: do not accept before close.
                    peer.sendall(response(inventory(PIN)))
                    start = monotonic_ns()
                    with self.assertRaises((ValueError, PermissionError)):
                        self.inspect(client, deadline_ns=start+100_000_000)
                    self.assertLess(monotonic_ns()-start, 2_000_000_000)
                    self.assertEqual(client.fileno(), -1)


if __name__ == '__main__':
    unittest.main()
