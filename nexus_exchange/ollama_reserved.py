"""Read-only preparation of a reserved Ollama request; never dispatches.

The runtime owner must serialize preparation, launch and halt, obtain both
Council inspections independently and enforce single-flight execution. A
successful check is not a launch lease, authenticated consent or model proof.
"""
from .advisory_current_scope import _compare_scope, _stamp
from .advisory_history_pin import match_history_pins, pin_for_snapshot
from .council_audit import validate_snapshot
from .local_advisory import _permit, _pin, _utc
from .ollama_request import prepare_generate

_TICKET = {'plan_id', 'attempt', 'reservation_id', 'request_sha256'}


def prepare_reserved_generate(store, ticket, original, current, model, model_sha256, *,
                              now, approved=None, halted=None, history_pin=None,
                              current_history_pin=None):
    """Rebuild exact reserved wire bytes after a fresh scope and ledger read.

    Does not reserve, consume, retry, release or recover attempts. Repeat reads
    are possible; the future owner must prevent replay at actual dispatch.
    """
    _permit(approved, halted)
    now = _utc(now)
    _pin(model_sha256)
    if (type(ticket) is not dict or set(ticket) != _TICKET
            or type(ticket['attempt']) is not int or not 1 <= ticket['attempt'] <= 3):
        raise ValueError('invalid advisory ticket')
    for key in _TICKET - {'attempt'}:
        _pin(ticket[key])
    original = validate_snapshot(original)
    current = validate_snapshot(current)
    if ticket['plan_id'] != original['plan_id'] or ticket['plan_id'] != current['plan_id']:
        raise ValueError('advisory ticket outside Council plan')
    state = store.status(ticket['plan_id'], halted=halted)
    if state['state'] != 'RESERVED':
        raise ValueError('open advisory reservation required')
    row = state['attempts'][-1]
    if (row['state'] != 'RESERVED' or any(ticket[k] != row[k] for k in
            ('attempt', 'reservation_id', 'request_sha256'))
            or row['model_sha256'] != model_sha256
            or row['snapshot_sha256'] != original['snapshot_sha256']):
        raise ValueError('advisory reservation mismatch')
    created = _stamp(row['reserved_at'])
    _compare_scope(original, current, created=created, now=now)
    pinned = match_history_pins(history_pin, current_history_pin)
    if pinned is not None:
        pin_for_snapshot(pinned, current)
    request, raw = prepare_generate(original, model, model_sha256, ticket['attempt'],
                                    now=created, approved=approved, halted=halted,
                                    history_pin=pinned)
    if request['request_sha256'] != ticket['request_sha256']:
        raise ValueError('rebuilt advisory request differs from reservation')
    return request, raw
