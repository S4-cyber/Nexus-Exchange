"""Offline owner-side preflight for a previously armed advisory reservation.

The marker and ledger live in separate databases. These checks are not an
atomic cross-database lease, replay prevention, or proof of worker drain.
The runtime owner must serialize reservation, halt, dispatch and cleanup.
"""
from . import advisory_launch_marker as marker
from .ollama_reserved import prepare_reserved_generate


def prepare_armed_generate(db, store, ticket, original, current, model, model_sha256, *,
                           now, approved=None, halted=None, history_pin=None,
                           current_history_pin=None):
    """Prepare bytes only while the exact reservation is durably armed.

    Never arm or clear a marker, consume an attempt, dispatch, or release a
    reservation on error. Both checks are read-only snapshots; the owner must
    maintain exclusive runtime ownership and recheck halt before dispatch.
    """
    if approved is not True or halted is not False:
        raise PermissionError('explicit local advisory consent and running state required')
    if type(ticket) is not dict:
        raise ValueError('invalid advisory ticket')
    ticket = dict(ticket)
    token = ticket.get('reservation_id')
    marker.require_armed(db, token)
    result = prepare_reserved_generate(store, ticket, original, current, model, model_sha256,
                                       now=now, approved=approved, halted=halted,
                                       history_pin=history_pin, current_history_pin=current_history_pin)
    marker.require_armed(db, token)
    return result
