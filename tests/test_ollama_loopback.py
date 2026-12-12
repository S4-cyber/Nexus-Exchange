import io
import json
import socket
import threading
import unittest
from time import monotonic_ns
from unittest.mock import MagicMock, Mock, patch

from nexus_exchange.advisory_fixture_transcript import FIXTURE_MODEL_SHA256
from nexus_exchange.ollama_loopback import inspect_loopback_inventory

MODEL = 'qwen3:4b'
PIN = 'a' * 64
REQUEST = (b'GET /api/tags HTTP/1.1\r\nHost: 127.0.0.1:11434\r\n'
           b'Accept: application/json\r\nAccept-Encoding: identity\r\n'
           b'Connection: close\r\n\r\n')


def body(pin=PIN):
    return json.dumps({'models': [dict(name=MODEL, model=MODEL, digest=pin)]}).encode('ascii')


def response(raw):
    return (b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: '
            + str(len(raw)).encode('ascii') + b'\r\n\r\n' + raw)


class LoopbackTests(unittest.TestCase):
    def inspect(self, **kwargs):
        options = dict(expected_model=MODEL, expected_sha256=PIN, approved=True,
                       halt_check=lambda: False, deadline_ns=monotonic_ns()+2_000_000_000)
        return inspect_loopback_inventory(**dict(options, **kwargs))

    def test_denied_before_socket_creation(self):
        with patch('nexus_exchange.ollama_loopback.socket.socket') as create:
            for options, error in ((dict(approved=None), PermissionError),
                                   (dict(approved=1), PermissionError),
                                   (dict(halt_check=lambda: None), PermissionError),
                                   (dict(deadline_ns=0), PermissionError),
                                   (dict(deadline_ns=monotonic_ns()+10_000_000_000), PermissionError),
                                   (dict(expected_model='other'), ValueError),
                                   (dict(expected_sha256='a'*12), ValueError),
                                   (dict(expected_sha256=FIXTURE_MODEL_SHA256), ValueError)):
                with self.subTest(options=options), self.assertRaises(error):
                    self.inspect(**options)
            create.assert_not_called()

    def stream(self, raw):
        stream = MagicMock()
        stream.__enter__.return_value = stream
        stream.getpeername.return_value = ('127.0.0.1', 11434)
        stream.getsockname.return_value = ('127.0.0.1', 40000)
        stream.send.side_effect = len
        stream.recv.side_effect = io.BytesIO(response(raw)).read
        return stream

    def test_fixed_origin_one_get_and_pin(self):
        for pin in (PIN, 'b'*64):
            stream = self.stream(body(pin))
            with patch('nexus_exchange.ollama_loopback.socket.socket', return_value=stream) as create:
                if pin == PIN:
                    self.assertEqual(self.inspect(), body())
                else:
                    with self.assertRaises(ValueError):
                        self.inspect()
                create.assert_called_once_with(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP)
                stream.connect.assert_called_once_with(('127.0.0.1', 11434))
                stream.send.assert_called_once_with(REQUEST)
                stream.close.assert_called_once()
                stream.__exit__.assert_called_once()
                for call in stream.settimeout.call_args_list:
                    self.assertTrue(0 < call.args[0] <= .2)

    def test_connect_failure_no_retry_or_request(self):
        stream = self.stream(body())
        stream.connect.side_effect = TimeoutError('private fixture')
        with patch('nexus_exchange.ollama_loopback.socket.socket', return_value=stream) as create:
            with self.assertRaisesRegex(ValueError, '^inventory loopback operation failed$'):
                self.inspect()
            create.assert_called_once()
        stream.connect.assert_called_once()
        stream.send.assert_not_called()
        stream.__exit__.assert_called_once()

    def test_halt_after_connect_closes_without_request(self):
        stream = self.stream(body())
        with patch('nexus_exchange.ollama_loopback.socket.socket', return_value=stream):
            with self.assertRaises(PermissionError):
                self.inspect(halt_check=Mock(side_effect=[False, False, False, True]))
        stream.connect.assert_called_once()
        stream.send.assert_not_called()
        stream.__exit__.assert_called_once()

    def test_owned_real_tcp(self):
        # Never connect to an existing service: this fixture must own the port.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                listener.bind(('127.0.0.1', 11434))
            except OSError as exc:
                self.skipTest('owned loopback fixture cannot bind: '+type(exc).__name__)
            listener.listen(1)
            listener.settimeout(2)
            seen = []
            errors = []

            def server():
                try:
                    peer, _ = listener.accept()
                    with peer:
                        peer.settimeout(2)
                        received = bytearray()
                        while len(received) < len(REQUEST):
                            part = peer.recv(len(REQUEST)-len(received))
                            if not part:
                                break
                            received.extend(part)
                        peer.sendall(response(body()))
                        peer.shutdown(socket.SHUT_WR)
                        seen.append((bytes(received), peer.recv(1)))
                except Exception as exc:
                    errors.append(type(exc).__name__)

            worker = threading.Thread(target=server, daemon=True)
            worker.start()
            try:
                self.assertEqual(self.inspect(), body())
            finally:
                worker.join(3)
            self.assertFalse(worker.is_alive())
            self.assertEqual(errors, [])
            self.assertEqual(seen, [(REQUEST, b'')])


if __name__ == '__main__':
    unittest.main()
