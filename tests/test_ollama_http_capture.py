import io
import unittest
from http.client import HTTPResponse
from time import monotonic_ns
from unittest.mock import Mock

from nexus_exchange.ollama_http_capture import capture_json_response


class FakeSocket:
    def __init__(self, raw):
        self.raw = raw

    def makefile(self, *_args, **_kwargs):
        return io.BytesIO(self.raw)


def response(headers, body, status=b'200 OK'):
    reply = HTTPResponse(FakeSocket(b'HTTP/1.1 ' + status + b'\r\n' +
                                       headers + b'\r\n\r\n' + body))
    reply.begin()
    return reply


class CaptureTests(unittest.TestCase):
    def capture(self, reply, **kwargs):
        options = dict(deadline_ns=monotonic_ns() + 1_000_000_000,
                       halt_check=lambda: False)
        return capture_json_response(reply, **dict(options, **kwargs))

    def test_real_stdlib_decoder_length_and_chunked(self):
        body = b'{"models":[]}'
        for framing, raw in [(b'Content-Length: 13', body),
                             (b'Transfer-Encoding: chunked', b'D\r\n' + body + b'\r\n0\r\n\r\n')]:
            with self.subTest(framing=framing):
                reply = response(b'Content-Type: application/json; charset=UTF-8\r\n' + framing, raw)
                self.assertEqual(self.capture(reply), body)

    def test_reject_bad_headers_before_read(self):
        valid = [('Content-Type', 'application/json'), ('Content-Length', '2')]
        for headers in [valid + [('content-length', '2')], valid + [('Transfer-Encoding', 'chunked')],
                        valid + [('Content-Encoding', 'gzip')], valid + [('Location', '/other')],
                        valid + [('Trailer', 'Digest')], [('Content-Type', 'text/html'), valid[1]],
                        [valid[0], ('Content-Length', '65537')], [valid[0], ('Content-Length', '+2')],
                        [valid[0]], valid + [('X-Bad', 'a\r\nb')]]:
            with self.subTest(headers=headers):
                reply = Mock(status=200, chunked=False, length=2)
                reply.getheaders.return_value = headers
                with self.assertRaises(ValueError):
                    self.capture(reply)
                reply.read.assert_not_called()

    def test_status_decoder_and_short_body(self):
        base = b'Content-Type: application/json\r\nContent-Length: 2'
        for reply in [response(base, b'{}', b'302 Found'), response(base, b'{')]:
            with self.assertRaises(ValueError):
                self.capture(reply)
        reply = Mock(status=200, chunked=True, length=None)
        reply.getheaders.return_value = [('Content-Type', 'application/json'), ('Content-Length', '2')]
        with self.assertRaises(ValueError):
            self.capture(reply)
        reply.read.assert_not_called()

    def test_chunked_budget_and_halt(self):
        base = b'Content-Type: application/json\r\nTransfer-Encoding: chunked'
        body = b'x' * 65537
        reply = response(base, b'10001\r\n' + body + b'\r\n0\r\n\r\n')
        with self.assertRaises(ValueError):
            self.capture(reply)
        reply = Mock(status=200, chunked=False, length=2)
        reply.getheaders.return_value = [('Content-Type', 'application/json'), ('Content-Length', '2')]
        reply.read.return_value = b'{}'
        with self.assertRaises(PermissionError):
            self.capture(reply, halt_check=lambda: None)
        reply.read.assert_not_called()
        with self.assertRaises(PermissionError):
            self.capture(reply, deadline_ns=0)
        reply.read.assert_not_called()
        with self.assertRaises(PermissionError):
            self.capture(reply, halt_check=Mock(side_effect=[False, False, True]))
        reply.read.assert_called_once()

    def test_boundary_and_sanitized_read_error(self):
        body = b'x' * 65536
        reply = response(b'Content-Type: application/json\r\nContent-Length: 65536', body)
        self.assertEqual(self.capture(reply), body)
        reply = Mock(status=200, chunked=False, length=2)
        reply.getheaders.return_value = [('Content-Type', 'application/json'), ('Content-Length', '2')]
        reply.read.side_effect = OSError('private data')
        with self.assertRaisesRegex(ValueError, '^advisory HTTP read failed$'):
            self.capture(reply)


if __name__ == '__main__':
    unittest.main()
