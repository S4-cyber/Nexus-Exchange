"""Offline frame for a single acquired advisory claim, not an IPC transport.

The exclusive owner supplies independent ticket/body pins to the receiver.
Neither a valid frame nor its hash authenticates a process, grants dispatch,
proves delivery or prevents replay outside the durable claim database. Do not
persist or log the frame; its body contains the bounded Council projection.
"""
from hashlib import sha256
import re

from .ollama_armed import claim_armed_generate, inspect_armed_dispatch
from .ollama_request import MAX_GENERATE_BYTES

_MAGIC = b'NEXUS-CLAIM-V1\x00'
_FIELDS = ('plan_id', 'reservation_id', 'request_sha256')
_HEADER_BYTES = len(_MAGIC) + 1 + 4 * 32 + 4


def _pin(value):
    if type(value) is not str or re.fullmatch('[0-9a-f]{64}', value) is None:
        raise ValueError('invalid staging digest')
    return bytes.fromhex(value)


def _ticket_prefix(ticket):
    if (type(ticket) is not dict or set(ticket) != set(_FIELDS) | {'attempt'}
            or type(ticket['attempt']) is not int or not 1 <= ticket['attempt'] <= 3):
        raise ValueError('invalid staging ticket')
    return _MAGIC + bytes([ticket['attempt']]) + b''.join(_pin(ticket[k]) for k in _FIELDS)


def _frame(prefix, body, pin):
    if type(body) is not bytes or not 1 <= len(body) <= MAX_GENERATE_BYTES:
        raise ValueError('invalid staged body size')
    if sha256(body).digest() != _pin(pin):
        raise ValueError('staged body digest mismatch')
    return prefix + _pin(pin) + len(body).to_bytes(4, 'big') + body


def open_staged_generate(frame, ticket, expected_body_sha256):
    """Decode exact bounded bytes using independently provided expected pins.

    Pure parser: no JSON parsing, network, model, authority or replay claim.
    Never use identities read from an untrusted frame as the expected pins.
    """
    prefix = _ticket_prefix(ticket)
    if (type(frame) is not bytes or not _HEADER_BYTES < len(frame)
            <= _HEADER_BYTES + MAX_GENERATE_BYTES):
        raise ValueError('invalid staged frame size')
    body = frame[_HEADER_BYTES:]
    if _frame(prefix, body, expected_body_sha256) != frame:
        raise ValueError('staged frame identity mismatch')
    return body


def _require_running(halt_check):
    try:
        running = halt_check() is False
    except Exception:
        running = False
    if not running:
        raise PermissionError('advisory staging halted or unknown')


def claim_and_stage_generate(db, store, ticket, original, current, model, model_sha256, *,
                             now, approved=None, halt_check=None, history_pin=None,
                             current_history_pin=None):
    """Acquire once, stage exact bytes, then recheck the durable records.

    A failure after acquisition leaves the claim consumed. Never restage,
    retry, clear or repair it automatically. The caller must hold exclusive
    ownership and independently recheck halt before actual worker activation.
    Separate SQLite snapshots are not atomic or rollback-resistant.
    """
    if approved is not True or not callable(halt_check):
        raise PermissionError('explicit advisory staging consent required')
    if type(ticket) is not dict:
        raise ValueError('invalid staging ticket')
    ticket = dict(ticket)
    prefix = _ticket_prefix(ticket)
    _require_running(halt_check)
    request, body = claim_armed_generate(db, store, ticket, original, current, model,
        model_sha256, now=now, approved=True, halted=False, history_pin=history_pin,
        current_history_pin=current_history_pin)
    if (type(request) is not dict or request.get('request_sha256') != ticket['request_sha256']
            or type(body) is not bytes or not 1 <= len(body) <= MAX_GENERATE_BYTES):
        raise ValueError('invalid acquired staging request')
    pin = sha256(body).hexdigest()
    receipt = inspect_armed_dispatch(db, ticket)
    if (receipt['state'] != 'CLAIM_RECORDED' or receipt['body_sha256'] != pin
            or receipt['request_sha256'] != ticket['request_sha256']
            or receipt['reservation_id'] != ticket['reservation_id']):
        raise PermissionError('exact advisory dispatch claim required')
    store.require_reserved_ticket(ticket)
    frame = _frame(prefix, body, pin)
    if inspect_armed_dispatch(db, ticket) != receipt:
        raise PermissionError('advisory dispatch claim changed')
    _require_running(halt_check)
    return frame, pin
