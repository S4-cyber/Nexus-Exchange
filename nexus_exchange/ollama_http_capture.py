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


def _framing(reply):
    if type(reply.status) is not int or reply.status != 200:
        raise ValueError('advisory HTTP status must be 200')
    headers = reply.getheaders()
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
        if (known['transfer-encoding'].lower() != 'chunked' or 'content-length' in known
                or reply.chunked is not True or reply.length is not None):
            raise ValueError('ambiguous advisory HTTP framing')
        return None
    length = known.get('content-length', '')
    if not re.fullmatch(r'[1-9][0-9]{0,4}', length):
        raise ValueError('explicit bounded advisory HTTP length required')
    length = int(length)
    if (length > MAX_HTTP_BODY or reply.chunked is not False
            or type(reply.length) is not int or reply.length != length):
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
