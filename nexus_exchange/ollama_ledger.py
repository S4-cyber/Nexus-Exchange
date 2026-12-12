"""Offline bridge from captured Ollama data to a reserved Council review.

A trusted runtime owner must supply the snapshots, manifest pin, consent and
worker-drain state. This is not transport, attestation or a runtime entry point.
"""
from .advisory_fixture_transcript import FIXTURE_MODEL_SHA256
from .local_advisory import _permit
from .ollama_advisory_wire import extract_completion, require_inventory_pin


def complete_captured_current(store, ticket, request, original, current, raw, *,
                              expected_model, expected_model_sha256,
                              inventory_before, inventory_after, now,
                              approved=None, halted=None, worker_drained=None,
                              history_pin=None, current_history_pin=None):
    """Admit captured data only through the existing exact reservation path.

    A rejection does not consume or release the reservation. The owner must
    resolve failures with the existing failure/recovery path after drain.
    Only the inner response and review digests are retained by the ledger;
    the captured envelopes are not durable evidence of model execution.
    """
    _permit(approved, halted)
    if worker_drained is not True:
        raise PermissionError('worker drain required')
    if (type(request) is not dict or expected_model_sha256 == FIXTURE_MODEL_SHA256
            or request.get('model_sha256') != expected_model_sha256):
        raise ValueError('advisory model pin mismatch')
    require_inventory_pin(inventory_before, expected_model, expected_model_sha256)
    require_inventory_pin(inventory_after, expected_model, expected_model_sha256)
    inner = extract_completion(raw, expected_model)
    return store.complete_current(ticket, request, original, current, inner,
                                  now=now, approved=approved, halted=halted,
                                  worker_drained=worker_drained, history_pin=history_pin,
                                  current_history_pin=current_history_pin)


def complete_claimed_current(db, store, ticket, original, current, raw, *,
                             expected_model, expected_model_sha256,
                             inventory_before, inventory_after, now,
                             approved=None, halted=None, worker_drained=None,
                             history_pin=None, current_history_pin=None):
    """Require the durable dispatch claim before admitting a captured reply.

    Rebuild the exact reserved wire request under the current Council scope;
    compare its digest with the receipt before invoking the existing ledger
    review. No caller-supplied request bytes, marker clear, retry or dispatch.
    A recorded claim is not proof of transmission, model identity or drain.
    The owner must serialize both databases, halt and worker lifecycle; these
    snapshots do not create an atomic cross-database transaction or detect
    restoration of old data. The ledger remains the single-use review gate.
    """
    from hashlib import sha256
    from .ollama_armed import inspect_armed_dispatch, prepare_armed_generate

    _permit(approved, halted)
    if worker_drained is not True:
        raise PermissionError('worker drain required')
    if type(ticket) is not dict:
        raise ValueError('invalid advisory ticket')
    ticket = dict(ticket)
    receipt = inspect_armed_dispatch(db, ticket)
    if receipt['state'] != 'CLAIM_RECORDED':
        raise PermissionError('durable advisory dispatch claim required')
    request, body = prepare_armed_generate(db, store, ticket, original, current,
        expected_model, expected_model_sha256, now=now, approved=approved,
        halted=halted, history_pin=history_pin, current_history_pin=current_history_pin)
    if inspect_armed_dispatch(db, ticket) != receipt:
        raise PermissionError('advisory dispatch claim changed')
    if (type(request) is not dict or request.get('request_sha256') != receipt['request_sha256']
            or request.get('model_sha256') != expected_model_sha256
            or type(body) is not bytes or not 1 <= len(body) <= 98304
            or sha256(body).hexdigest() != receipt['body_sha256']):
        raise ValueError('rebuilt advisory wire request differs from dispatch claim')
    return complete_captured_current(store, ticket, request, original, current, raw,
        expected_model=expected_model, expected_model_sha256=expected_model_sha256,
        inventory_before=inventory_before, inventory_after=inventory_after, now=now,
        approved=approved, halted=halted, worker_drained=worker_drained,
        history_pin=history_pin, current_history_pin=current_history_pin)
