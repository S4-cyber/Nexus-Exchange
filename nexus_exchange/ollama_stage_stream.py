"""Bounded receive of one staged claim from a trusted nonblocking adapter.

The owner supplies an exclusive stream, independently retained ticket/body pins,
nonblocking reads and a halt callback. EOF is required, not inferred from a
header length. This helper does not create, close or authenticate a pipe or
process, deliver bytes to a model, prove OS/server drain or authorize dispatch.
A blocked callback cannot be interrupted here; native containment and cleanup
remain owner obligations. Never persist or log frames or retry a consumed claim.
"""
from time import monotonic_ns, sleep

from .ollama_staging import (_HEADER_BYTES, MAX_GENERATE_BYTES, _pin,
                             _require_running, _ticket_prefix, open_staged_generate)

_MAX_FRAME = _HEADER_BYTES + MAX_GENERATE_BYTES
_CHUNK = 4096


def receive_staged_generate(read_chunk, ticket, expected_body_sha256, *,
                            halt_check, timeout_ms=5000):
    """Return exact body only at EOF, within a cooperative monotonic deadline.

    read_chunk(n) must return at most n bytes, b'' only for actual EOF, or
    None for would-block. Any other result or read error is terminal. The
    exclusive owner must close/terminate and reconcile after any failure.
    The trusted caller, not stream content, supplies the expected identities.
    """
    if not callable(read_chunk) or not callable(halt_check):
        raise TypeError('owned stream and halt callbacks required')
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 5000:
        raise ValueError('invalid staged stream budget')
    if type(ticket) is not dict:
        raise ValueError('invalid staging ticket')
    ticket = dict(ticket)
    _ticket_prefix(ticket)
    _pin(expected_body_sha256)
    last = monotonic_ns()
    deadline = last + timeout_ms * 1_000_000

    def guard():
        nonlocal last
        _require_running(halt_check)
        now = monotonic_ns()
        if now < last:
            raise PermissionError('staged stream clock invalid')
        last = now
        if now >= deadline:
            raise TimeoutError('staged stream deadline exceeded')

    frame = bytearray()
    while True:
        guard()
        # Reserve a single extra byte to detect data beyond the maximum,
        # without allocating an unbounded frame or mistaking capacity for EOF.
        limit = min(_CHUNK, _MAX_FRAME + 1 - len(frame))
        try:
            chunk = read_chunk(limit)
        except Exception:
            raise PermissionError('staged stream read failed') from None
        guard()
        if chunk is None:
            sleep(min(0.01, (deadline - last) / 1_000_000_000))
            continue
        if type(chunk) is not bytes or len(chunk) > limit:
            raise ValueError('invalid staged stream chunk')
        if not chunk:
            body = open_staged_generate(bytes(frame), ticket, expected_body_sha256)
            guard()
            return body
        if len(frame) + len(chunk) > _MAX_FRAME:
            raise ValueError('staged stream size exceeded')
        frame.extend(chunk)
