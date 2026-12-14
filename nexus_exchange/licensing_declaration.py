"""Owner-declared qualification hypotheses; no authentication or authority."""
from copy import deepcopy
from datetime import datetime
import re
import unicodedata
from urllib.parse import urlsplit

_FIELDS = {'requirements', 'source'}
_STORED = _FIELDS | {'observation_sha256', 'evidence_sha256', 'declared_at'}
_KEYS = {'category', 'jurisdiction', 'qualification'}


def _require(ok):
    if not ok:
        raise ValueError('Invalid pending qualification declaration.')


def _pin(value):
    return type(value) is str and re.fullmatch(r'[0-9a-f]{64}', value) is not None


def _time(value):
    _require(type(value) is str and 1 <= len(value) <= 64)
    parsed = datetime.fromisoformat(value)
    _require(parsed.utcoffset() is not None)
    return parsed


def _input(value):
    _require(type(value) is dict and set(value) == _FIELDS)
    reqs = value['requirements']
    _require(type(reqs) is list and 1 <= len(reqs) <= 12)
    seen = set()
    for req in reqs:
        _require(type(req) is dict and set(req) == _KEYS)
        _require(all(type(v) is str and re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}', v) for v in req.values()))
        key = tuple(req[k] for k in sorted(_KEYS))
        _require(key not in seen)
        seen.add(key)
    source = value['source']
    _require(type(source) is str and 1 <= len(source) <= 512 and '\\' not in source
             and not any(c.isspace() or unicodedata.category(c).startswith('C') for c in source))
    url = urlsplit(source)
    _require(url.scheme == 'https' and bool(url.hostname) and url.username is None
             and url.password is None and url.port in (None, 443) and '?' not in source and '#' not in source)


def validate_declaration(value, observation_sha256, observed_at):
    _require(type(value) is dict and set(value) == _STORED)
    _input({k: value[k] for k in _FIELDS})
    _require(_pin(observation_sha256) and value['observation_sha256'] == observation_sha256
             and _pin(value['evidence_sha256']))
    _require(_time(value['declared_at']) >= _time(observed_at))


def build_declaration(value, observation_sha256, observed_at, declared_at, evidence_sha256):
    """Bind an unverified, nonempty requirements proposal to one observation."""
    _input(value)
    result = dict(deepcopy(value), observation_sha256=observation_sha256,
                  declared_at=declared_at, evidence_sha256=evidence_sha256)
    validate_declaration(result, observation_sha256, observed_at)
    return result
