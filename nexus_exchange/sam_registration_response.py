"""Offline single-record SAM v3 response validation; never follows links.

The response and caller timestamps are untrusted; this is not a transport,
issuer authentication, or authorization. Only the registration section is
accepted. Unknown envelope fields fail closed rather than guessing pagination.
"""
import json
from hashlib import sha256
from .sam_registration import inspect_registration, _pairs, _constant, _REQUIRED

_MAX_RESPONSE = 131072
_ERROR = 'Invalid or ambiguous public SAM registration response.'


def _require(condition):
    if not condition:
        raise ValueError(_ERROR)


def inspect_response(raw, *, expected_uei, observed_at, now, halted=None):
    if halted is not False:
        raise PermissionError('Registration response inspection paused or halt unknown.')
    _require(type(raw) is bytes and 0 < len(raw) <= _MAX_RESPONSE)
    try:
        obj = json.loads(raw.decode('utf-8'), object_pairs_hook=_pairs,
                         parse_constant=_constant)
        _require(type(obj) is dict and {'totalRecords', 'entityData'} <= obj.keys()
                 and obj.keys() <= {'totalRecords', 'entityData', 'links'})
        _require(type(obj['totalRecords']) is int and obj['totalRecords'] == 1)
        rows = obj['entityData']
        _require(type(rows) is list and len(rows) == 1)
        if 'links' in obj:
            links = obj['links']
            _require(type(links) is dict and links.keys() <= {'selfLink', 'nextLink', 'previousLink'})
            _require(links.get('nextLink') is None and links.get('previousLink') is None)
            link = links.get('selfLink')
            _require(link is None or (type(link) is str and 0 < len(link) <= 4096))
        _require(type(rows[0]) is dict and set(rows[0]) == {'entityRegistration'})
        row = rows[0]['entityRegistration']
        _require(type(row) is dict and _REQUIRED <= row.keys())
        _require(all(value is None or (type(value) is str and len(value) <= 4096)
                     for value in row.values()))
        selected = json.dumps({'entityRegistration': {key: row[key] for key in sorted(_REQUIRED)}},
                              sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')
        report = inspect_registration(selected, expected_uei=expected_uei,
                                      observed_at=observed_at, now=now, halted=halted)
    except (ValueError, UnicodeError, RecursionError, OverflowError):
        raise ValueError(_ERROR) from None
    return dict(report, response_sha256=sha256(raw).hexdigest(),
                response_schema='sam-v3-single-registration-response',
                selection_schema='sam-v3-required-fields-canonical-json-v1')
