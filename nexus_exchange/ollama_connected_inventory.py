"""Fixed read-only inventory exchange on a trusted, already-connected stream.

No connection creation, model invocation, runtime entry point or authority.
The owner must supply a real exclusive IPv4 TCP stream, enforce process-level
containment and validate the returned inventory against an independent pin.
"""
from time import monotonic_ns

from .ollama_http_capture import capture_wire_json_response
from .ollama_advisory_wire import _validate_inventory_pin, require_inventory_pin
from .advisory_fixture_transcript import FIXTURE_MODEL_SHA256

_REQUEST = (b'GET /api/tags HTTP/1.1\r\nHost: 127.0.0.1:11434\r\n'
            b'Accept: application/json\r\nAccept-Encoding: identity\r\n'
            b'Connection: close\r\n\r\n')
_MAX_NS = 5_000_000_000
_POLL_SECONDS = .2


def _remaining(deadline_ns, halt_check):
    if type(deadline_ns) is not int:
        raise PermissionError('inventory deadline')
    try:
        running = halt_check() is False
    except Exception:
        running = False
    if not running:
        raise PermissionError('inventory halted or unknown')
    remaining = deadline_ns - monotonic_ns()
    if not 0 < remaining <= _MAX_NS:
        raise PermissionError('inventory deadline')
    return min(remaining / 1_000_000_000, _POLL_SECONDS)


def _endpoint(value):
    return (type(value) is tuple and len(value) == 2
            and type(value[0]) is str and value[0] == '127.0.0.1'
            and type(value[1]) is int and 1 <= value[1] <= 65535)


def capture_connected_inventory(stream, *, deadline_ns, halt_check, approved=None):
    """Consume and close an owner-supplied stream, returning untrusted JSON bytes.

    One GET only; never retry a send, follow redirects, reuse the connection,
    or accept data after the framed response. Read timeouts poll halt/deadline.
    Socket timeout enforcement depends on the trusted stream implementation;
    peer addresses and EOF do not attest server identity or server-side drain.
    This helper is not wired into the application or allowed to open a socket.
    """
    def arm():
        seconds = _remaining(deadline_ns, halt_check)
        try:
            stream.settimeout(seconds)
        except Exception:
            raise ValueError('inventory stream timeout setup failed') from None

    def read(amount):
        while True:
            arm()
            try:
                data = stream.recv(amount)
            except TimeoutError:
                continue
            except Exception:
                raise ValueError('inventory stream read failed') from None
            _remaining(deadline_ns, halt_check)
            if type(data) is not bytes or len(data) > amount:
                raise ValueError('inventory stream invalid read')
            return data

    try:
        if approved is not True:
            raise PermissionError('inventory consent required')
        _remaining(deadline_ns, halt_check)
        try:
            peer, local = stream.getpeername(), stream.getsockname()
        except Exception:
            raise ValueError('inventory endpoint unavailable') from None
        if not (_endpoint(peer) and peer[1] == 11434 and _endpoint(local)):
            raise PermissionError('inventory endpoint outside loopback scope')
        offset = 0
        while offset < len(_REQUEST):
            arm()
            try:
                count = stream.send(_REQUEST[offset:])
            except Exception:
                raise ValueError('inventory stream write failed') from None
            _remaining(deadline_ns, halt_check)
            if type(count) is not int or not 1 <= count <= len(_REQUEST) - offset:
                raise ValueError('inventory stream invalid write')
            offset += count
        body = capture_wire_json_response(read, deadline_ns=deadline_ns, halt_check=halt_check)
        if read(1) != b'':
            raise ValueError('inventory stream trailing data')
        _remaining(deadline_ns, halt_check)
    finally:
        try:
            stream.close()
        except Exception:
            raise PermissionError('inventory stream close unconfirmed') from None
    _remaining(deadline_ns, halt_check)
    return body


def inspect_connected_inventory(stream, *, expected_model, expected_sha256,
                                deadline_ns, halt_check, approved=None):
    """Consume the stream and return captured bytes only for an independent pin.

    Validate the owner-selected pin before any stream I/O, including rejecting
    the synthetic fixture identity. Close on every outcome. Matching a server
    assertion does not attest weights, freshness, consent or server drain.
    This read-only inspection grants no inference or commercial authority.
    """
    try:
        _validate_inventory_pin(expected_model, expected_sha256)
        if expected_sha256 == FIXTURE_MODEL_SHA256:
            raise ValueError('fixture model cannot be used for Ollama')
    except ValueError:
        try:
            stream.close()
        except Exception:
            raise PermissionError('inventory stream close unconfirmed') from None
        raise
    raw = capture_connected_inventory(stream, deadline_ns=deadline_ns,
                                      halt_check=halt_check, approved=approved)
    require_inventory_pin(raw, expected_model, expected_sha256)
    _remaining(deadline_ns, halt_check)
    return raw
