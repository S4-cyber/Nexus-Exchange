"""Bounded capture from an already-open trusted HTTP decoder; no connections.

This is only a body-admission boundary for a future isolated loopback worker.
It does not authenticate the server, enforce socket deadlines during a blocking
read, prove inference, or guarantee server-side cancellation/drain. The owner
must close the connection without reuse and independently validate the bytes.
"""
import re
from time import monotonic_ns

MAX_HTTP_BODY = 65536
_MAX_HEADERS = 64
_MAX_HEADER_BYTES = 8192
_READ_SIZE = 8192
_TOKEN = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+")
_JSON_TYPE = re.compile(r'application/json(?:[ \t]*;[ \t]*charset[ \t]*=[ \t]*utf-8)?', re.I)
_REJECT = {'location', 'content-range', 'trailer', 'upgrade'}
_SINGLE = {'content-type', 'content-length', 'transfer-encoding', 'content-encoding'}


def _check(deadline_ns, halt_check):
    if type(deadline_ns) is not int or monotonic_ns() >= deadline_ns:
        raise PermissionError('advisory HTTP deadline')
    try:
        running = halt_check() is False
    except Exception:
        running = False
    if not running:
        raise PermissionError('advisory HTTP halted or unknown')
    if monotonic_ns() >= deadline_ns:
        raise PermissionError('advisory HTTP deadline')


def _declared_framing(headers):
    if type(headers) not in (list, tuple) or len(headers) > _MAX_HEADERS:
        raise ValueError('advisory HTTP header count')
    known = {}
    size = 0
    for pair in headers:
        if type(pair) not in (list, tuple) or len(pair) != 2:
            raise ValueError('invalid advisory HTTP header')
        name, value = pair
        if (type(name) is not str or type(value) is not str
                or not 1 <= len(name) <= 128 or len(value) > 1024
                or not _TOKEN.fullmatch(name)
                or any(not (32 <= ord(c) <= 126 or c == '\t') for c in value)):
            raise ValueError('invalid advisory HTTP header')
        size += len(name) + len(value) + 4
        if size > _MAX_HEADER_BYTES:
            raise ValueError('advisory HTTP header budget')
        name = name.lower()
        if name in _REJECT or (name in _SINGLE and name in known):
            raise ValueError('unsupported or ambiguous advisory HTTP header')
        if name in _SINGLE:
            known[name] = value.strip(' \t')
    if not _JSON_TYPE.fullmatch(known.get('content-type', '')):
        raise ValueError('advisory HTTP JSON content type required')
    if known.get('content-encoding', 'identity').lower() != 'identity':
        raise ValueError('compressed advisory HTTP body forbidden')
    if 'transfer-encoding' in known:
        if known['transfer-encoding'].lower() != 'chunked' or 'content-length' in known:
            raise ValueError('ambiguous advisory HTTP framing')
        return None
    length = known.get('content-length', '')
    if not re.fullmatch(r'[1-9][0-9]{0,4}', length):
        raise ValueError('explicit bounded advisory HTTP length required')
    length = int(length)
    if length > MAX_HTTP_BODY:
        raise ValueError('advisory HTTP length mismatch or budget')
    return length


def _framing(reply):
    if type(reply.status) is not int or reply.status != 200:
        raise ValueError('advisory HTTP status must be 200')
    length = _declared_framing(reply.getheaders())
    if length is None:
        if reply.chunked is not True or reply.length is not None:
            raise ValueError('ambiguous advisory HTTP framing')
    elif reply.chunked is not False or type(reply.length) is not int or reply.length != length:
        raise ValueError('advisory HTTP length mismatch or budget')
    return length


def capture_json_response(reply, *, deadline_ns, halt_check):
    """Read at most the configured body cap plus one detection byte.

    The caller must own the decoder and enforce an absolute socket/worker
    timeout separately. No retry, redirect, decompression or JSON interpretation.
    Header bounds are post-decode, and chunk syntax/trailers are the decoder's
    responsibility. This function must not be used to reuse a connection.
    """
    _check(deadline_ns, halt_check)
    expected = _framing(reply)
    limit = MAX_HTTP_BODY if expected is None else expected
    body = bytearray()
    while True:
        _check(deadline_ns, halt_check)
        amount = min(_READ_SIZE, limit - len(body) + 1)
        try:
            chunk = reply.read(amount)
        except Exception:
            raise ValueError('advisory HTTP read failed') from None
        _check(deadline_ns, halt_check)
        if type(chunk) is not bytes or len(chunk) > amount:
            raise ValueError('invalid advisory HTTP read')
        if not chunk:
            break
        if len(body) + len(chunk) > limit:
            raise ValueError('advisory HTTP body exceeds budget')
        body.extend(chunk)
    if not body or (expected is not None and len(body) != expected):
        raise ValueError('incomplete advisory HTTP body')
    return bytes(body)


_MAX_CHUNKS = 1024
_MAX_WIRE_BYTES = MAX_HTTP_BODY + _MAX_HEADER_BYTES + _MAX_CHUNKS * 16 + 16
_STATUS = re.compile(rb'HTTP/1\.1 200(?: [\x20-\x7e]*)?')
_CHUNK_SIZE = re.compile(rb'(?:0|[1-9A-Fa-f][0-9A-Fa-f]{0,4})')


class _WireReader:
    def __init__(self, read, deadline_ns, halt_check):
        self.read = read
        self.deadline_ns = deadline_ns
        self.halt_check = halt_check
        self.buffer = bytearray()
        self.received = 0

    def check(self):
        _check(self.deadline_ns, self.halt_check)

    def pull(self, wanted):
        self.check()
        amount = min(wanted, _READ_SIZE, _MAX_WIRE_BYTES - self.received)
        if amount <= 0:
            raise ValueError('advisory HTTP wire budget')
        try:
            data = self.read(amount)
        except Exception:
            raise ValueError('advisory HTTP read failed') from None
        self.check()
        if type(data) is not bytes or len(data) > amount:
            raise ValueError('advisory HTTP invalid wire read')
        if not data:
            raise ValueError('advisory HTTP premature EOF')
        self.received += len(data)
        self.buffer.extend(data)

    def line(self, limit):
        while True:
            self.check()
            index = self.buffer.find(b'\n')
            if index >= 0:
                if (index + 1 > limit or index < 1 or self.buffer[index - 1] != 13
                        or b'\r' in self.buffer[:index - 1]):
                    raise ValueError('advisory HTTP invalid wire line')
                result = bytes(self.buffer[:index - 1])
                del self.buffer[:index + 1]
                return result
            if len(self.buffer) >= limit:
                raise ValueError('advisory HTTP wire line budget')
            self.pull(limit - len(self.buffer))

    def exact(self, count):
        while len(self.buffer) < count:
            self.pull(count - len(self.buffer))
        self.check()
        result = bytes(self.buffer[:count])
        del self.buffer[:count]
        return result


def capture_wire_json_response(read, *, deadline_ns, halt_check):
    """Admit one strict raw HTTP/1.1 response from a trusted bounded reader.

    No network operations or connection ownership here. Enforce raw header,
    body, chunk count and wire budgets before parsing downstream JSON. Reject
    extensions, trailers, invalid delimiters and buffered trailing bytes. This
    intentionally supports a conservative subset of HTTP. The caller must
    enforce an absolute blocking-read deadline, close without reuse and prove
    server drain separately; no guarantee about bytes arriving after framing.
    """
    reader = _WireReader(read, deadline_ns, halt_check)
    status = reader.line(256)
    if not _STATUS.fullmatch(status):
        raise ValueError('advisory HTTP status must be 200')
    remaining = _MAX_HEADER_BYTES - len(status) - 2
    headers = []
    while True:
        line = reader.line(min(remaining, 1155))
        remaining -= len(line) + 2
        if not line:
            break
        if len(headers) >= _MAX_HEADERS:
            raise ValueError('advisory HTTP header count')
        name, separator, value = line.partition(b':')
        if not separator:
            raise ValueError('invalid advisory HTTP header')
        try:
            headers.append((name.decode('ascii'), value.decode('ascii')))
        except UnicodeError:
            raise ValueError('invalid advisory HTTP header') from None
    length = _declared_framing(headers)
    if length is not None:
        body = reader.exact(length)
    else:
        body = bytearray()
        count = 0
        while True:
            line = reader.line(7)
            if not _CHUNK_SIZE.fullmatch(line):
                raise ValueError('advisory HTTP invalid chunk size')
            size = int(line, 16)
            if size == 0:
                if reader.exact(2) != b'\r\n':
                    raise ValueError('advisory HTTP trailers forbidden')
                break
            count += 1
            if count > _MAX_CHUNKS or size > MAX_HTTP_BODY - len(body):
                raise ValueError('advisory HTTP chunk budget')
            body.extend(reader.exact(size))
            if reader.exact(2) != b'\r\n':
                raise ValueError('advisory HTTP invalid chunk delimiter')
        body = bytes(body)
    reader.check()
    if not body or reader.buffer:
        raise ValueError('advisory HTTP empty body or trailing bytes')
    return body
