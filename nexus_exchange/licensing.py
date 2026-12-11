"""Local qualification review, never legal advice, execution or commercial authority."""
from copy import deepcopy
from datetime import date, datetime
import json
import re
import unicodedata
from urllib.parse import urlsplit

from .licensing_binding import build_candidate, validate_binding
from .licensing_declaration import build_declaration
from .licensing_demand import summarize_proposals

MAX_ROWS = 24
MAX_BYTES = 32768
REVIEW_DAYS = 30
CATEGORIES = ('government', 'legal', 'real-estate')
_REQ = {'category', 'jurisdiction', 'qualification'}
_CREDENTIAL = _REQ | {'id', 'entity', 'reference', 'source', 'starts', 'expires'}
_OPPORTUNITY = {'id', 'entity', 'title', 'source', 'requirements'}
_REVIEW = {'state', 'reviewed_on', 'evidence_sha256'}
_SLUG = re.compile(r'[a-z0-9][a-z0-9-]{0,63}')
_PIN = re.compile(r'[0-9a-f]{64}')


def _require(ok):
    if not ok:
        raise ValueError('Invalid licensing record or review.')


def _slug(value):
    _require(type(value) is str and _SLUG.fullmatch(value))


def _text(value, limit):
    _require(type(value) is str and 0 < len(value) <= limit and value == value.strip()
             and not any(unicodedata.category(c).startswith('C') for c in value))


def _source(value):
    _text(value, 512)
    url = urlsplit(value)
    _require(url.scheme == 'https' and bool(url.hostname) and url.username is None
             and url.password is None and not any(c.isspace() for c in value))


def _day(value):
    _require(type(value) is str and len(value) == 10)
    parsed = date.fromisoformat(value)
    _require(parsed.isoformat() == value)
    return parsed


def _pin(value):
    _require(type(value) is str and _PIN.fullmatch(value))


def _requirement(row):
    _require(type(row) is dict and set(row) == _REQ)
    for key in _REQ:
        _slug(row[key])
    return tuple(row[key] for key in ('category', 'jurisdiction', 'qualification'))


def _row(row, kind, stored):
    if stored and kind == 'opportunities' and type(row) is dict and 'scout' in row:
        validate_binding(row)
        return
    fields = _CREDENTIAL if kind == 'credentials' else _OPPORTUNITY
    _require(type(row) is dict and set(row) == (fields | _REVIEW if stored else fields))
    _slug(row['id'])
    _slug(row['entity'])
    _source(row['source'])
    if kind == 'credentials':
        _requirement({key: row[key] for key in _REQ})
        _text(row['reference'], 256)
        _require(_day(row['starts']) < _day(row['expires']))
    else:
        _text(row['title'], 160)
        reqs = row['requirements']
        if reqs is not None:
            _require(type(reqs) is list and len(reqs) <= 12)
            keys = [_requirement(req) for req in reqs]
            _require(len(set(keys)) == len(keys))
    if stored:
        state = row['state']
        _require(type(state) is str and state in ('pending', 'confirmed', 'inactive'))
        _require(kind == 'credentials' or state != 'inactive')
        if state == 'confirmed' or (state == 'inactive' and row['reviewed_on'] is not None):
            _day(row['reviewed_on'])
            _pin(row['evidence_sha256'])
            _require(kind == 'credentials' or row['requirements'] is not None)
        else:
            _require(row['reviewed_on'] is None and row['evidence_sha256'] is None)


def _validate(data, stored):
    _require(type(data) is dict and set(data) == {'version', 'credentials', 'opportunities'}
             and type(data['version']) is int and data['version'] == 1)
    for kind in ('credentials', 'opportunities'):
        rows = data[kind]
        _require(type(rows) is list and len(rows) <= MAX_ROWS)
        for row in rows:
            _row(row, kind, stored)
        _require(len({row['id'] for row in rows}) == len(rows))
    _require(len(json.dumps(data, allow_nan=False).encode('utf-8')) <= MAX_BYTES)
    return data


def empty():
    return dict(version=1, credentials=[], opportunities=[])


def validate(data):
    return _validate(data, True)


def import_candidates(current, incoming):
    """Strict candidate-only import; changed/replaced records lose review status."""
    validate(current)
    _validate(incoming, False)
    result = deepcopy(current)
    for kind in ('credentials', 'opportunities'):
        by_id = {row['id']: row for row in result[kind]}
        for row in incoming[kind]:
            prior = by_id.get(row['id'])
            # Manual manifests cannot replace a provenance-bound record.
            _require(prior is None or 'scout' not in prior)
            if prior is not None and {k: v for k, v in prior.items() if k not in _REVIEW} == row:
                continue
            by_id[row['id']] = dict(deepcopy(row), state='pending', reviewed_on=None,
                                    evidence_sha256=None)
        result[kind] = list(by_id.values())
    return validate(result)


def stage_scout(current, selected, queue, entity, *, confirmed=False):
    """Persist an exact historical observation as pending only, with owner consent."""
    validate(current)
    _require(confirmed is True)
    bound = build_candidate(selected, queue, entity)
    result = deepcopy(current)
    rows = {row['id']: row for row in result['opportunities']}
    prior = rows.get(bound['id'])
    if prior is not None:
        _require('scout' in prior)
        previous = datetime.fromisoformat(prior['scout']['retrieved_at'])
        observed = datetime.fromisoformat(bound['scout']['retrieved_at'])
        if bound == {k: v for k, v in prior.items() if k != 'declaration'}:
            return result
        _require(observed > previous)
    rows[bound['id']] = bound
    result['opportunities'] = list(rows.values())
    return validate(result)


def _selected(result, kind, identifier):
    _require(kind in ('credentials', 'opportunities'))
    _slug(identifier)
    matches = [row for row in result[kind] if row['id'] == identifier]
    _require(len(matches) == 1)
    return matches[0]


def declare_scout(current, identifier, selected, queue, proposal, evidence_sha256, *, confirmed=False):
    """Record a local, observation-bound hypothesis without promoting the lead."""
    validate(current)
    _require(confirmed is True)
    result = deepcopy(current)
    row = _selected(result, 'opportunities', identifier)
    _require('scout' in row)
    bound = build_candidate(selected, queue, row['entity'])
    _require(bound == {k: v for k, v in row.items() if k != 'declaration'})
    binding = row['scout']
    declared = build_declaration(proposal, binding['observation_sha256'],
                                 binding['retrieved_at'], queue['evaluated_at'], evidence_sha256)
    if 'declaration' in row:
        _require(datetime.fromisoformat(declared['declared_at']) >=
                 datetime.fromisoformat(row['declaration']['declared_at']))
    row['declaration'] = declared
    return validate(result)


def review(current, kind, identifier, today, evidence_sha256, *, confirmed=False):
    """Trusted local owner records a manual review; never independent verification."""
    validate(current)
    _require(confirmed is True and type(today) is date)
    _pin(evidence_sha256)
    result = deepcopy(current)
    row = _selected(result, kind, identifier)
    _require(row['state'] != 'inactive' and 'scout' not in row)
    if kind == 'credentials':
        _require(_day(row['starts']) <= today < _day(row['expires']))
    else:
        _require(row['requirements'] is not None)
    row.update(state='confirmed', reviewed_on=today.isoformat(), evidence_sha256=evidence_sha256)
    return validate(result)


def deactivate(current, identifier):
    validate(current)
    result = deepcopy(current)
    row = _selected(result, 'credentials', identifier)
    row.update(state='inactive')
    return validate(result)


def _fresh(row, today):
    return (row['state'] == 'confirmed' and
            0 <= (today - _day(row['reviewed_on'])).days < REVIEW_DAYS)


def _credential_status(row, today):
    if row['state'] == 'inactive':
        return 'INACTIVE'
    if not _day(row['starts']) <= today < _day(row['expires']):
        return 'OUTSIDE_VALIDITY'
    return 'OWNER_REVIEW_CURRENT' if _fresh(row, today) else 'REVIEW_REQUIRED'


def project(current, today, *, halted=False):
    """Redacted, dynamically grouped priority view. Recompute, never persist eligibility."""
    validate(current)
    _require(type(today) is date)
    categories = set(CATEGORIES)
    credentials, opportunities = [], []
    active = set()
    for row in current['credentials']:
        key = _requirement({k: row[k] for k in _REQ})
        categories.add(key[0])
        status = _credential_status(row, today)
        if status == 'OWNER_REVIEW_CURRENT':
            active.add((row['entity'], key))
        days_until_expiry = (_day(row['expires']) - today).days
        days_until_recheck = (min(days_until_expiry, REVIEW_DAYS - (today - _day(row['reviewed_on'])).days)
                              if status == 'OWNER_REVIEW_CURRENT' else 0)
        credentials.append(dict(id=row['id'], requirement=key, expires=row['expires'], status=status,
                                days_until_expiry=days_until_expiry, days_until_recheck=days_until_recheck))
    proposals = summarize_proposals(current['opportunities'], active)
    categories.update(proposals['categories'])
    for row in current['opportunities']:
        keys = [_requirement(req) for req in (row['requirements'] or [])]
        categories.update(key[0] for key in keys)
        missing = [key for key in keys if (row['entity'], key) not in active]
        if halted is not False:
            status = 'PAUSED'
        elif not _fresh(row, today) or row['requirements'] is None:
            status = 'REVIEW_REQUIRED'
        elif missing:
            status = 'LICENSE_HOLD'
        elif keys:
            status = 'CURRENT_REVIEWED_LICENSE'
        else:
            status = 'NO_REVIEWED_REQUIREMENT'
        projected = dict(id=row['id'], title=row['title'], requirements=keys,
                         missing=missing, status=status)
        if 'scout' in row:
            projected['scout'] = deepcopy(row['scout'])
            if 'declaration' in row:
                projected['declaration'] = deepcopy(row['declaration'])
                projected.update(proposals['by_lead'][row['id']])
        opportunities.append(projected)
    order = {'NO_REVIEWED_REQUIREMENT': 0, 'CURRENT_REVIEWED_LICENSE': 1,
             'LICENSE_HOLD': 2, 'REVIEW_REQUIRED': 3, 'PAUSED': 4}
    opportunities.sort(key=lambda row: (order[row['status']], row['title'].casefold(), row['id']))
    credentials.sort(key=lambda row: (row['requirement'], row['id']))
    return dict(categories=sorted(categories), opportunities=opportunities,
                credentials=credentials, proposal_demand=proposals['groups'],
                external_authority=False)
