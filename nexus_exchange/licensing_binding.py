"""Bind a selected historical Scout observation to a pending local record.

Only trusted local archive projections are accepted by the calling workflow.
Pins identify observations; they do not authenticate an issuer or grant authority.
"""
from datetime import datetime
from hashlib import sha256
import re
import unicodedata
from urllib.parse import urlsplit

from .licensing_declaration import validate_declaration

_SOURCES = ('sam', 'ted', 'uk_tender', 'uk_contracts', 'canada')
_FIELDS = {'source', 'key', 'observation_sha256', 'retrieved_at'}
_HOLD = 'HISTORICAL_OBSERVATION_REVALIDATION_REQUIRED'


def _require(ok):
    if not ok:
        raise ValueError('Invalid or changed Scout licensing observation.')


def _pin(value):
    return type(value) is str and re.fullmatch(r'[0-9a-f]{64}', value) is not None


def _time(value):
    _require(type(value) is str and 1 <= len(value) <= 64)
    parsed = datetime.fromisoformat(value)
    _require(parsed.utcoffset() is not None)
    return parsed


def _text(value, limit):
    _require(type(value) is str and 0 < len(value) <= limit and value == value.strip()
             and not any(unicodedata.category(c).startswith('C') for c in value))


def _identity(entity, source, key):
    _require(type(entity) is str and re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}', entity))
    _require(type(source) is str and source in _SOURCES and _pin(key))
    return sha256(('nexus-licensing-scout-v1:' + entity + ':' + source + ':' + key).encode('ascii')).hexdigest()


def _metadata(title, source_url):
    _text(title, 160)
    _text(source_url, 512)
    parts = urlsplit(source_url)
    _require(parts.scheme == 'https' and bool(parts.hostname) and parts.username is None
             and parts.password is None and parts.port in (None, 443)
             and not any(c.isspace() for c in source_url) and '\\' not in source_url)


def validate_binding(row):
    """Pending-only record invariant; no caller may promote bound records yet."""
    fields = {'id', 'entity', 'title', 'source', 'requirements', 'state',
              'reviewed_on', 'evidence_sha256', 'scout'}
    _require(type(row) is dict and set(row) in (fields, fields | {'declaration'}))
    binding = row['scout']
    _require(type(binding) is dict and set(binding) == _FIELDS)
    _require(row['id'] == _identity(row['entity'], binding['source'], binding['key']))
    _require(_pin(binding['observation_sha256']))
    _time(binding['retrieved_at'])
    _metadata(row['title'], row['source'])
    _require(row['state'] == 'pending' and all(row[k] is None for k in
             ('requirements', 'reviewed_on', 'evidence_sha256')))
    if 'declaration' in row:
        validate_declaration(row['declaration'], binding['observation_sha256'], binding['retrieved_at'])


def _candidate(row):
    _require(type(row) is dict and set(row) == _FIELDS | {'title', 'source_url', 'blockers',
             'requirements', 'status', 'execution_eligible', 'external_authority'})
    _require(type(row['source']) is str and row['source'] in _SOURCES and _pin(row['key'])
             and _pin(row['observation_sha256']) and row['requirements'] is None
             and row['status'] == 'REVIEW_REQUIRED' and row['execution_eligible'] is False
             and row['external_authority'] is False)
    blockers = row['blockers']
    _require(type(blockers) is list and 1 <= len(blockers) <= 80 and _HOLD in blockers
             and all(type(b) is str and re.fullmatch(r'[A-Z][A-Z0-9_]{0,95}', b) for b in blockers))
    return _time(row['retrieved_at'])


def build_candidate(selected, queue, entity):
    """Match exact displayed row against a newly read bounded local queue."""
    observed = _candidate(selected)
    _metadata(selected['title'], selected['source_url'])
    _require(type(queue) is dict and queue.get('format') == 'nexus-licensing-scout-queue-v1'
             and queue.get('external_authority') is False)
    rows = queue.get('candidates')
    _require(type(rows) is list and 1 <= len(rows) <= 24 and type(queue.get('returned')) is int
             and queue['returned'] == len(rows) and _time(queue.get('evaluated_at')) >= observed)
    seen = set()
    matched = None
    for row in rows:
        _candidate(row)
        identity = (row['source'], row['key'])
        _require(identity not in seen)
        seen.add(identity)
        if identity == (selected['source'], selected['key']):
            matched = row
    _require(matched == selected)
    result = dict(id=_identity(entity, selected['source'], selected['key']), entity=entity,
                  title=selected['title'], source=selected['source_url'], requirements=None,
                  state='pending', reviewed_on=None, evidence_sha256=None,
                  scout={k: selected[k] for k in sorted(_FIELDS)})
    validate_binding(result)
    return result
