"""Offline source planning projection; never fetch links or grant authority."""
from datetime import date
from hashlib import sha256
import json
import re

MAX_BYTES = 64 * 1024
MAX_SOURCES = 64
_SCHEMA = 'nexus-scout-public-source-roadmap-v1'
_FIELDS = {'schema', 'reviewed_on', 'purpose', 'runtime_enabled', 'execution_authority',
           'source_count', 'sources', 'project'}
_TEXT_FIELDS = ('name', 'proposed_cadence', 'access', 'scope', 'limitations', 'next_step')
_ROW_FIELDS = {'id', 'documentation', 'operative_priority', 'exchange_priority', 'status', *_TEXT_FIELDS}
_DOC = re.compile(r'https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}(?:/[A-Za-z0-9._~/-]*)?')


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError('duplicate source roadmap key')
        result[key] = value
    return result


def _constant(_value):
    raise ValueError('nonstandard source roadmap number')


def _text(value):
    return type(value) is str and 1 <= len(value) <= 512 and value.isprintable() and bool(value.strip())


def project_sources(raw):
    """Validate exact input bytes and rank review candidates, not permissions.

    The digest identifies bytes only; it does not authenticate their author,
    validate provider terms or prove that the documentation is current.
    """
    if type(raw) is not bytes or not 1 <= len(raw) <= MAX_BYTES:
        raise ValueError('source roadmap size')
    try:
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=_pairs, parse_constant=_constant)
    except (ValueError, RecursionError) as error:
        raise ValueError('invalid source roadmap JSON') from error
    if (type(data) is not dict or set(data) != _FIELDS or data['schema'] != _SCHEMA
            or data['project'] != 'exchange' or data['purpose'] != 'read-only planning'
            or data['runtime_enabled'] is not False or data['execution_authority'] is not False
            or type(data['reviewed_on']) is not str
            or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', data['reviewed_on'])):
        raise ValueError('source roadmap schema or authority')
    date.fromisoformat(data['reviewed_on'])
    rows = data['sources']
    if (type(rows) is not list or not 1 <= len(rows) <= MAX_SOURCES
            or type(data['source_count']) is not int or data['source_count'] != len(rows)):
        raise ValueError('source roadmap count')
    seen = set()
    for row in rows:
        if (type(row) is not dict or set(row) != _ROW_FIELDS
                or type(row['id']) is not str or not re.fullmatch(r'[a-z][a-z0-9_]{0,63}', row['id'])
                or row['id'] in seen or row['status'] != 'review_required'
                or any(type(row[k]) is not int or not 1 <= row[k] <= 5
                       for k in ('operative_priority', 'exchange_priority'))
                or any(not _text(row[k]) for k in _TEXT_FIELDS)
                or type(row['documentation']) is not str or len(row['documentation']) > 512
                or not _DOC.fullmatch(row['documentation'])):
            raise ValueError('invalid source roadmap entry')
        seen.add(row['id'])
    return dict(schema=_SCHEMA, project='exchange', purpose='read-only planning',
                reviewed_on=data['reviewed_on'], registry_sha256=sha256(raw).hexdigest(),
                runtime_enabled=False, execution_authority=False, source_count=len(rows),
                sources=sorted(rows, key=lambda row: (-row['exchange_priority'], row['id'])))
