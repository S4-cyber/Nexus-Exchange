import io
import unittest
from time import monotonic_ns
from unittest.mock import Mock

from nexus_exchange.ollama_http_capture import capture_wire_json_response


LENGTH = b'Content-Type: application/json\r\nContent-Length: 2\r\n'
CHUNKED = b'Content-Type: application/json\r\nTransfer-Encoding: chunked\r\n'


def wire(headers, body, status=b'HTTP/1.1 200 OK'):
    return status + b'\r\n' + headers + b'\r\n' + body


class RawCaptureTests(unittest.TestCase):
    def capture(self, raw, *, fragment=8192, **kwargs):
        stream = io.BytesIO(raw)
        options = dict(deadline_ns=monotonic_ns() + 2_000_000_000,
                       halt_check=lambda: False)
        return capture_wire_json_response(lambda n: stream.read(min(n, fragment)),
                                          **dict(options, **kwargs))

    def test_valid_length_and_chunked_fragmented(self):
        for fragment in (1, 3, 8192):
            for headers, body in ((LENGTH, b'{}'), (CHUNKED, b'1\r\n{\r\n1\r\n}\r\n0\r\n\r\n')):
                with self.subTest(fragment=fragment, headers=headers):
                    self.assertEqual(self.capture(wire(headers, body), fragment=fragment), b'{}')

    def test_malformed_chunks_never_become_valid_json(self):
        for body in (b'2\r\n{}\r\n0\r\n', b'2\r\n{}XX0\r\n\r\n',
                     b'2\r\n{}\r\n0\r\nX: z\r\n\r\n', b'2;foo=bar\r\n{}\r\n0\r\n\r\n',
                     b'2\n{}\r\n0\r\n\r\n', b'+2\r\n{}\r\n0\r\n\r\n',
                     b'2\r\n{', b'0\r\n\r\n', b'10001\r\n'):
            with self.subTest(body=body), self.assertRaises(ValueError):
                self.capture(wire(CHUNKED, body))

    def test_strict_headers_and_framing(self):
        for raw in (wire(LENGTH, b'{}', b'HTTP/1.1 302 Found'), wire(LENGTH, b'{'),
                    wire(LENGTH+b'Content-Length: 2\r\n', b'{}'),
                    wire(CHUNKED+b'Content-Length: 2\r\n', b'{}'),
                    wire(LENGTH+b'X: value\r\n folded\r\n', b'{}'),
                    wire(LENGTH+b'X : value\r\n', b'{}'),
                    wire(LENGTH+b'Trailer: Digest\r\n', b'{}'),
                    wire(LENGTH+b'X: \xff\r\n', b'{}'),
                    wire(LENGTH, b'{}extra'), wire(LENGTH.replace(b'\r\n', b'\n'), b'{}')):
            with self.subTest(raw=raw[:128]), self.assertRaises(ValueError):
                self.capture(raw)

    def test_raw_header_chunk_and_body_budgets(self):
        body = b'x'*65536
        self.assertEqual(self.capture(wire(LENGTH.replace(b'Length: 2', b'Length: 65536'), body)), body)
        self.assertEqual(self.capture(wire(CHUNKED, b'10000\r\n'+body+b'\r\n0\r\n\r\n')), body)
        for raw in (wire(LENGTH+b'X: '+b'x'*8192+b'\r\n', b'{}'),
                    wire(LENGTH+b'X: x\r\n'*65, b'{}'),
                    wire(CHUNKED, b'1\r\nx\r\n'*1025+b'0\r\n\r\n'),
                    wire(CHUNKED, b'10000\r\n'+body+b'\r\n1\r\nx\r\n0\r\n\r\n')):
            with self.subTest(size=len(raw)), self.assertRaises(ValueError):
                self.capture(raw)

    def test_halt_deadline_and_read_contract(self):
        raw = wire(LENGTH, b'{}')
        for options in (dict(deadline_ns=0), dict(halt_check=lambda: None),
                        dict(halt_check=Mock(side_effect=[False, True]))):
            with self.subTest(options=options), self.assertRaises(PermissionError):
                self.capture(raw, **options)
        for read in (lambda n: b'x'*(n+1), lambda n: 'text', Mock(side_effect=OSError('private'))):
            with self.subTest(read=read), self.assertRaisesRegex(ValueError, '^advisory HTTP (read failed|invalid wire read)$'):
                capture_wire_json_response(read, deadline_ns=monotonic_ns()+1_000_000_000,
                                           halt_check=lambda: False)


if __name__ == '__main__':
    unittest.main()
