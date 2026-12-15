"""Strict local-only input for hypothetical qualification cost scenarios."""
import json

from .licensing_acquisition import (_require, _slug, _key, _cost,
                                    _MAX_REQUIREMENTS, estimate_registry_bundle)

MAX_SCENARIO_BYTES = 32768


def _pairs(pairs):
    result = {}
    for name, value in pairs:
        _require(name not in result)
        result[name] = value
    return result


def _integer(token):
    _require(len(token) <= 13)
    return int(token)


def _reject(_token):
    raise ValueError('Only integer scenario numbers are allowed.')


def parse_scenario(raw):
    """Accept only a bounded versioned JSON manifest, never a grant or quote."""
    _require(type(raw) is bytes and 0 < len(raw) <= MAX_SCENARIO_BYTES)
    try:
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=_pairs,
                           parse_int=_integer, parse_float=_reject, parse_constant=_reject)
    except (ValueError, RecursionError):
        raise ValueError('Invalid qualification scenario manifest.') from None
    _require(type(value) is dict and set(value) == {'version', 'entity', 'acquisitions'})
    _require(type(value['version']) is int and value['version'] == 1 and _slug(value['entity']))
    items = value['acquisitions']
    _require(type(items) is list and len(items) <= _MAX_REQUIREMENTS)
    seen = set()
    normalized = []
    for item in items:
        _require(type(item) is dict and set(item) == {'requirement', 'upfront_usd_cents', 'annual_usd_cents'})
        _require(type(item['requirement']) is list)
        key = _key(tuple(item['requirement']))
        _require(key not in seen)
        seen.add(key)
        normalized.append(dict(requirement=key, upfront_usd_cents=_cost(item['upfront_usd_cents']),
                               annual_usd_cents=_cost(item['annual_usd_cents'])))
    return value['entity'], normalized


def evaluate_scenario(raw, current, today, *, halted=None):
    """Evaluate against one current registry snapshot, without writing any data."""
    if halted is not False:
        raise PermissionError('Qualification simulation halted or state unknown.')
    entity, acquisitions = parse_scenario(raw)
    return entity, estimate_registry_bundle(current, entity, today, acquisitions, halted=halted)


def evaluate_current_scenario(raw, load_registry, utc_day, allowed):
    """Observe a stable local registry and UTC day; do not claim atomicity."""
    def check():
        if allowed() is not True:
            raise PermissionError('Qualification simulation paused.')

    check()
    current = load_registry()
    day = utc_day()
    check()
    entity, result = evaluate_scenario(raw, current, day, halted=False)
    check()
    fresh = load_registry()
    if fresh != current or utc_day() != day:
        raise PermissionError('Qualification scenario snapshot changed.')
    check()
    return entity, day, result
