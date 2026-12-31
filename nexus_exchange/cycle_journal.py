"""Read-only correlation of a saved Scout brief with validated journal events."""
from datetime import datetime
from typing import NamedTuple
from .shortlist_review import changes, review_scope_text
import sqlite3
from hashlib import sha256
from .cycle_history import encode, decode


_EXPECTED = {
    'Completed': 'succeeded',
    'Partial coverage': 'succeeded',
    'No sources enabled': 'succeeded',
    'Sources unavailable': 'failed',
    'Research needs attention': 'failed',
}


def _stamp(value):
    if type(value) is not str or len(value) > 64:
        raise ValueError('invalid timestamp')
    stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if stamp.utcoffset() is None:
        raise ValueError('offset required')
    return stamp


class _Outcome(NamedTuple):
    message: str
    digest_matches: bool = False


def describe_outcome(brief, read_history):
    return _outcome(brief, read_history).message


def shortlist_digest(brief, events):
    """Pin a modern shortlist to its terminal journal event, including row order."""
    if not _outcome(brief, lambda: events).digest_matches:
        raise ValueError("Unconfirmed Scout report")
    if (brief.get("shortlist_available") is not True or
            type(brief.get("external_actions")) is not int or brief["external_actions"] != 0):
        raise ValueError("Shortlist unavailable")
    rows = brief["shortlist"]
    review_scope_text(brief.get("shortlist_scope"), rows, brief["sources"])
    for row in rows:
        if any(type(row.get(key)) is not str or not row[key] for key in ("notice_id", "title", "url")):
            raise ValueError("Incomplete shortlist")
    return sha256(encode(brief)).hexdigest()


def _outcome(brief, read_history):
    """Correlate IDs, timing and optional local content hash; never grant authority.

    read_history must return the independently validated, bounded journal history.
    No storage writes, retries or guessed terminal transitions are performed.
    """
    if 'cycle_id' not in brief:
        return _Outcome('Journal: legacy report — completion unconfirmed')
    key = brief['cycle_id']
    if type(key) is not str or len(key) != 32 or any(c not in '0123456789abcdef' for c in key):
        return _Outcome('Journal: invalid cycle ID — completion unconfirmed')
    try:
        matches = [item for item in read_history() if item.task_id == key]
    except (ValueError, sqlite3.Error, OSError):
        return _Outcome('Journal: unavailable — completion unconfirmed')
    if not matches:
        return _Outcome('Journal: no matching cycle — completion unconfirmed')
    if any(item.target != 'Autonomous Scout cycle' for item in matches):
        return _Outcome('Journal: target mismatch — completion unconfirmed')
    last = matches[-1]
    if last.state in ('queued', 'running', 'cancelled', 'interrupted'):
        return _Outcome(f'Journal: {last.state} — completion unconfirmed')
    if last.state not in ('succeeded', 'failed'):
        return _Outcome('Journal: unknown outcome — completion unconfirmed')
    status = brief.get('status')
    if type(status) is not str or _EXPECTED.get(status) != last.state:
        return _Outcome('Journal: status mismatch — completion unconfirmed')
    try:
        running = next(item for item in matches if item.state == 'running')
        if not _stamp(running.timestamp) <= _stamp(brief.get('finished')) <= _stamp(last.timestamp):
            raise ValueError('timestamp order')
    except (ValueError, OverflowError, StopIteration):
        return _Outcome('Journal: timing mismatch — completion unconfirmed')
    digest = getattr(last, "report_sha256", None)
    if digest is None:
        return _Outcome(f'Journal: {last.state} (cycle ID match only)')
    try:
        raw = encode(brief)
        decode(raw)
    except (ValueError, TypeError, RecursionError, OverflowError):
        return _Outcome('Journal: invalid report — completion unconfirmed')
    if sha256(raw).hexdigest() != digest:
        return _Outcome('Journal: digest mismatch — completion unconfirmed')
    return _Outcome(f'Journal: {last.state} (report digest matches; local evidence only)', True)


def comparison(current, previous, history):
    """Only compare adjacent Scout cycles bound to one validated journal snapshot."""
    unavailable = "Comparison unavailable. Check both reports and their journal entries."
    if not all(_outcome(brief, lambda: history).digest_matches for brief in (current, previous)):
        return unavailable
    preceding = None
    for event in history:
        if event.target != "Autonomous Scout cycle" or event.state != "queued":
            continue
        if event.task_id == current["cycle_id"]:
            if preceding != previous["cycle_id"]:
                return unavailable
            try:
                return changes(current, previous)
            except (KeyError, TypeError, ValueError):
                return unavailable
        preceding = event.task_id
    return unavailable
