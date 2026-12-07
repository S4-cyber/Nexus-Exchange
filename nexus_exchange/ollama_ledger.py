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
