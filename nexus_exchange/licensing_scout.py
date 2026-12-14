"""Read-only licensing review queue from validated local Scout history.

Pins identify archived observations, not independently authenticated evidence.
No legal classification, credential matching, registry writes or authority.
"""
from datetime import datetime
import re
from urllib.parse import urlsplit

MAX_CANDIDATES = 24
MAX_HISTORY = 100
_SOURCES = frozenset(('sam', 'ted', 'uk_tender', 'uk_contracts', 'canada', 'usaspending'))


def _require(condition):
    if not condition:
        raise ValueError('Invalid Scout licensing review input.')


def _stamp(value):
    _require(type(value) is str and len(value) <= 64)
    parsed = datetime.fromisoformat(value)
    _require(parsed.utcoffset() is not None)
    return parsed


def _pin(value):
    return type(value) is str and re.fullmatch(r'[0-9a-f]{64}', value) is not None


def _text(value, limit):
    return (type(value) is str and 0 < len(value) <= limit and
            not any(ord(c) < 32 or ord(c) == 127 or 0xd800 <= ord(c) <= 0xdfff for c in value))


def project_history(report):
    """Project only a trusted LeadStore.browse result; never a remote report."""
    _require(type(report) is dict and report.get('format') == 'nexus-scout-history-v1')
    _stamp(report.get('evaluated_at'))
    rows = report.get('leads')
    matched = report.get('matched')
    _require(type(rows) is list and len(rows) <= MAX_HISTORY and
             type(report.get('returned')) is int and report['returned'] == len(rows) and
             type(matched) is int and len(rows) <= matched <= 10000 and
             report.get('truncated') is (matched > len(rows)))
    candidates, seen = [], set()
    awards = 0
    for row in rows:
        _require(type(row) is dict)
        source, key, pin = row.get('source'), row.get('key'), row.get('observation_sha256')
        _require(type(source) is str and source in _SOURCES and _pin(key) and _pin(pin))
        identity = (source, key)
        _require(identity not in seen)
        seen.add(identity)
        _require(all(row.get(flag) is False for flag in
                     ('research_candidate', 'execution_eligible', 'external_authority')) and
                 'cash_exposure' in row and row['cash_exposure'] is None)
        _stamp(row.get('retrieved_at'))
        title, url, blockers = row.get('title'), row.get('source_url'), row.get('blockers')
        _require(_text(title, 512) and _text(url, 2048) and
                 not any(c.isspace() for c in url) and '\\' not in url)
        parts = urlsplit(url)
        _require(parts.scheme == 'https' and bool(parts.hostname) and
                 parts.username is None and parts.password is None and parts.port in (None, 443))
        _require(type(blockers) is list and 1 <= len(blockers) <= 80 and
                 all(type(b) is str and re.fullmatch(r'[A-Z][A-Z0-9_]{0,95}', b) for b in blockers) and
                 'HISTORICAL_OBSERVATION_REVALIDATION_REQUIRED' in blockers)
        if source == 'usaspending':
            awards += 1
            continue
        candidates.append(dict(source=source, key=key, observation_sha256=pin,
                               title=title, source_url=url, retrieved_at=row['retrieved_at'],
                               blockers=list(blockers), requirements=None, status='REVIEW_REQUIRED',
                               execution_eligible=False, external_authority=False))
    return dict(format='nexus-licensing-scout-queue-v1', evaluated_at=report['evaluated_at'],
                archive_matched=matched, excluded_historical_awards=awards,
                returned=min(len(candidates), MAX_CANDIDATES),
                incomplete=report['truncated'] or len(candidates) > MAX_CANDIDATES,
                candidates=candidates[:MAX_CANDIDATES], external_authority=False)


def _open_archive(path):
    from .lead_store import LeadStore
    return LeadStore.open_read_only(path)


def read_queue(path, *, now, halt_check):
    """Use the existing validating read-only archive, never create or mutate it."""
    def guard():
        if not callable(halt_check) or halt_check() is not False:
            raise PermissionError('Scout licensing review paused.')
    guard()
    _require(type(now) is datetime and now.utcoffset() is not None)
    with _open_archive(path) as store:
        report = store.browse(now=now, limit=MAX_HISTORY, halted=False)
    guard()
    result = project_history(report)
    guard()
    return result
