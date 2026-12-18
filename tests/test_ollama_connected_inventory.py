import unittest
from time import monotonic_ns
from unittest.mock import patch

from nexus_exchange.ollama_connected_inventory import capture_connected_inventory


class FixtureStream:
    def __init__(self, response=b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 13\r\n\r\n{"models":[]}'):
        self.response = response
        self.sent = bytearray()
        self.timeouts = []
        self.closed = 0
        self.peer = ('127.0.0.1', 11434)
        self.local = ('127.0.0.1', 40000)
        self.events = []

    def getpeername(self):
        return self.peer

    def getsockname(self):
        return self.local

    def settimeout(self, seconds):
        self.timeouts.append(seconds)

    def send(self, raw):
        amount = min(7, len(raw))
        self.sent.extend(raw[:amount])
        return amount

    def recv(self, amount):
        if self.events:
            raise self.events.pop(0)
        result = self.response[:min(amount, 3)]
        self.response = self.response[len(result):]
        return result

    def close(self):
        self.closed += 1


class ConnectedInventoryTests(unittest.TestCase):
    def capture(self, stream, **kwargs):
        options = dict(deadline_ns=monotonic_ns()+2_000_000_000,
                       halt_check=lambda: False, approved=True)
        return capture_connected_inventory(stream, **dict(options, **kwargs))

    def test_exact_fixed_request_partial_io_and_close(self):
        stream = FixtureStream()
        self.assertEqual(self.capture(stream), b'{"models":[]}')
        self.assertEqual(stream.sent, b'GET /api/tags HTTP/1.1\r\nHost: 127.0.0.1:11434\r\nAccept: application/json\r\nAccept-Encoding: identity\r\nConnection: close\r\n\r\n')
        self.assertEqual(stream.closed, 1)
        self.assertTrue(all(0 < x <= .2 for x in stream.timeouts))

    def test_no_io_without_consent_or_exact_ipv4_endpoints(self):
        for changes, options in (({}, {'approved': 1}), ({}, {'halt_check': lambda: None}),
                                 ({'peer': ('127.0.0.2', 11434)}, {}),
                                 ({'peer': ('127.0.0.1', 80)}, {}),
                                 ({'local': ('192.0.2.1', 40000)}, {}),
                                 ({'peer': ('::1', 11434, 0, 0)}, {})):
            stream = FixtureStream()
            for name, value in changes.items():
                setattr(stream, name, value)
            with self.subTest(changes=changes, options=options), self.assertRaises((ValueError, PermissionError)):
                self.capture(stream, **options)
            self.assertEqual(stream.sent, b'')
            self.assertEqual(stream.closed, 1)

    def test_read_timeout_polling_and_no_send_retry(self):
        stream = FixtureStream()
        stream.events = [TimeoutError('private')]
        self.assertEqual(self.capture(stream), b'{"models":[]}')
        stream = FixtureStream()
        with patch.object(stream, 'send', side_effect=TimeoutError('private')) as send:
            with self.assertRaisesRegex(ValueError, '^inventory stream write failed$'):
                self.capture(stream)
            send.assert_called_once()
        self.assertEqual(stream.closed, 1)

    def test_halt_and_deadline_on_poll(self):
        stream = FixtureStream()
        stream.events = [TimeoutError()]
        with self.assertRaisesRegex(ValueError, '^advisory HTTP read failed$'):
            self.capture(stream, halt_check=lambda: not stream.events)
        self.assertEqual(stream.closed, 1)
        for deadline in (0, monotonic_ns()+10_000_000_000):
            stream = FixtureStream()
            with self.assertRaises(PermissionError):
                self.capture(stream, deadline_ns=deadline)
            self.assertEqual(stream.sent, b'')
            self.assertEqual(stream.closed, 1)
        stream = FixtureStream()
        clock = [monotonic_ns()]
        deadline = clock[0]+1_000_000_000

        def expire(_amount):
            clock[0] = deadline
            raise TimeoutError()

        with patch('nexus_exchange.ollama_connected_inventory.monotonic_ns', lambda: clock[0]), \
                patch.object(stream, 'recv', side_effect=expire):
            with self.assertRaisesRegex(ValueError, '^advisory HTTP read failed$'):
                self.capture(stream, deadline_ns=deadline)
        self.assertEqual(stream.closed, 1)

    def test_reject_trailing_and_close_failure(self):
        stream = FixtureStream()
        stream.response += b'X'
        with self.assertRaises(ValueError):
            self.capture(stream)
        self.assertEqual(stream.closed, 1)
        stream = FixtureStream()
        with patch.object(stream, 'close', side_effect=OSError('private')):
            with self.assertRaisesRegex(PermissionError, '^inventory stream close unconfirmed$'):
                self.capture(stream)

    def test_invalid_send_and_recv_contracts(self):
        for value in (0, True, 100000):
            stream = FixtureStream()
            with patch.object(stream, 'send', return_value=value), self.assertRaises(ValueError):
                self.capture(stream)
            self.assertEqual(stream.closed, 1)
        stream = FixtureStream()
        with patch.object(stream, 'recv', return_value='private'), self.assertRaises(ValueError):
            self.capture(stream)
        self.assertEqual(stream.closed, 1)
