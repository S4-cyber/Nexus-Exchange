"""Offline Ollama wire checks; no network, inference, or authority.

A trusted owner supplies a pinned manifest digest independently of the
inventory being checked. A server's report is not proof of loaded weights.
Extracted completion bytes still require the existing Council validator.
"""
import json
import math
import re

MAX_WIRE_BYTES = 65536
MAX_COMPLETION_BYTES = 16384
_ALLOWED_MODELS = frozenset({'qwen3:4b', 'qwen3:14b'})
_COMPLETION_KEYS = frozenset({
    'model', 'created_at', 'response', 'done', 'done_reason', 'context',
    'thinking', 'total_duration', 'load_duration', 'prompt_eval_count',
    'prompt_eval_cached_count', 'prompt_eval_duration', 'eval_count', 'eval_duration',
})


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError('duplicate wire member')
        result[key] = value
    return result


def _constant(_value):
    raise ValueError('nonfinite wire number')


def _float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError('nonfinite wire number')
    return number


def _object(raw):
    if type(raw) is not bytes or not 1 <= len(raw) <= MAX_WIRE_BYTES:
        raise ValueError('wire byte budget exceeded')
    try:
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=_pairs,
                           parse_constant=_constant, parse_float=_float)
    except (ValueError, UnicodeError, RecursionError):
        raise ValueError('invalid wire JSON') from None
    if type(value) is not dict:
        raise ValueError('wire object required')
    return value


def _model(model):
    if type(model) is not str or model not in _ALLOWED_MODELS:
        raise ValueError('unsupported advisory model')


def _validate_inventory_pin(expected_model, expected_sha256):
    _model(expected_model)
    if (type(expected_sha256) is not str or
            not re.fullmatch('[0-9a-f]{64}', expected_sha256) or
            expected_sha256 == '0' * 64):
        raise ValueError('full nonzero manifest digest required')


def require_inventory_pin(raw, expected_model, expected_sha256):
    """Check bounded /api/tags or /api/ps JSON against an existing pin.

    Do not derive approval from the response or accept shortened CLI IDs.
    Duplicate or inconsistent aliases are rejected even if one row matches.
    """
    _validate_inventory_pin(expected_model, expected_sha256)
    value = _object(raw)
    rows = value.get('models')
    if set(value) != {'models'} or type(rows) is not list or len(rows) > 256:
        raise ValueError('invalid model inventory')
    matches = []
    for row in rows:
        if type(row) is not dict:
            raise ValueError('invalid inventory row')
        if row.get('name') == expected_model or row.get('model') == expected_model:
            if row.get('name') != expected_model or row.get('model') != expected_model:
                raise ValueError('inconsistent model aliases')
            matches.append(row)
    if len(matches) != 1 or matches[0].get('digest') != expected_sha256:
        raise ValueError('model pin missing, ambiguous or changed')
    return expected_sha256


def extract_completion(raw, expected_model):
    """Unwrap only a complete, bounded, non-thinking /api/generate reply.

    Returns untrusted UTF-8 bytes, not a validated advisory response. Never
    expose these bytes to the UI, store them, or act on them before review.
    """
    _model(expected_model)
    value = _object(raw)
    if (not set(value) <= _COMPLETION_KEYS or value.get('model') != expected_model or
            value.get('done') is not True or value.get('done_reason') != 'stop' or
            value.get('thinking', '') != '' or type(value.get('response')) is not str):
        raise ValueError('invalid or incomplete advisory completion')
    try:
        response = value['response'].encode('utf-8')
    except UnicodeError:
        raise ValueError('invalid completion encoding') from None
    if not 1 <= len(response) <= MAX_COMPLETION_BYTES:
        raise ValueError('completion byte budget exceeded')
    return response


def review_captured_advice(raw, request, snapshot, *, expected_model,
                           expected_model_sha256, inventory_before,
                           inventory_after, now, approved=None, halted=None,
                           history_pin=None):
    """Check captured inventories and reply, then revalidate Council scope.

    The trusted caller supplies an independently selected manifest pin and
    consent. Captured inventories are assertions, not proof of freshness,
    model identity, execution or weight integrity. No transport is performed.
    """
    from .local_advisory import _permit, review_response
    from .advisory_fixture_transcript import FIXTURE_MODEL_SHA256

    _permit(approved, halted)
    if (expected_model_sha256 == FIXTURE_MODEL_SHA256 or type(request) is not dict or
            request.get('model_sha256') != expected_model_sha256):
        raise ValueError('advisory model pin mismatch')
    require_inventory_pin(inventory_before, expected_model, expected_model_sha256)
    require_inventory_pin(inventory_after, expected_model, expected_model_sha256)
    inner = extract_completion(raw, expected_model)
    return review_response(inner, request, snapshot, now=now, approved=approved,
                           halted=halted, history_pin=history_pin)
