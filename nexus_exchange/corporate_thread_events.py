"""Bounded display projection of already validated local thread events.

Recheck the chain at the presentation boundary; hashes are not authentication.
No addresses, message bodies, file paths, or external authority are accepted.
"""
from datetime import datetime, timezone
from hashlib import sha256
import json
import re

_MAX_EVENTS = 32
_KINDS = frozenset(('SIMULATED_REPLY', 'LOCAL_EVIDENCE_DECLARATION', 'LOCAL_FOLLOWUP_DRAFT'))
_FIELDS = {'thread_id', 'parent_sha256', 'sequence', 'kind', 'evidence_reference',
           'recorded_at', 'event_sha256'}


def _pin(value):
    if type(value) is not str or re.fullmatch('[0-9a-f]{64}', value) is None:
        raise ValueError('invalid event identity')
    return value


def _stamp(value):
    if type(value) is not str or len(value) != 32 or not value.endswith('+00:00'):
        raise ValueError('invalid event timestamp')
    parsed = datetime.fromisoformat(value)
    if (parsed.utcoffset() is None or
            parsed.astimezone(timezone.utc).isoformat(timespec='microseconds') != value):
        raise ValueError('noncanonical event timestamp')
    return value


def validate_thread_root(thread_id, draft_id, recipient_id, created_at):
    """Bind the event chain root to its exact retained draft, recipient and creation time."""
    identity = dict(format='nexus-correspondence-thread-v1', draft_id=_pin(draft_id),
                    recipient_id=_pin(recipient_id), created_at=_stamp(created_at))
    expected = sha256(json.dumps(identity, sort_keys=True, separators=(',', ':'),
        ensure_ascii=True).encode('ascii')).hexdigest()
    if _pin(thread_id) != expected:
        raise ValueError('thread root does not match retained scope')


def project_events(thread_id, head_sha256, created_at, events):
    """Return detached, canonical metadata for an exact held thread head."""
    parent = _pin(thread_id)
    _pin(head_sha256)
    previous = _stamp(created_at)
    if type(events) is not list or len(events) > _MAX_EVENTS:
        raise ValueError('invalid event history capacity')
    result, references = [], set()
    for sequence, row in enumerate(events, 1):
        if (type(row) is not dict or set(row) != _FIELDS
                or row['thread_id'] != thread_id or row['parent_sha256'] != parent
                or type(row['sequence']) is not int or row['sequence'] != sequence
                or type(row['kind']) is not str or row['kind'] not in _KINDS):
            raise ValueError('invalid local event metadata')
        stamp = _stamp(row['recorded_at'])
        reference = row['evidence_reference']
        match = (re.fullmatch(r'sha256:[0-9a-f]{64};bytes:([1-9][0-9]{0,8})', reference)
                 if type(reference) is str and len(reference) <= 87 else None)
        if (stamp < previous or match is None or int(match.group(1)) > 16*1024*1024
                or reference in references):
            raise ValueError('invalid event provenance')
        payload = {k: v for k, v in row.items() if k != 'event_sha256'}
        digest = sha256(json.dumps(payload, sort_keys=True, separators=(',', ':'),
            ensure_ascii=True).encode('ascii')).hexdigest()
        if _pin(row['event_sha256']) != digest:
            raise ValueError('event digest mismatch')
        result.append(dict(row))
        references.add(reference)
        parent, previous = digest, stamp
    if parent != head_sha256:
        raise ValueError('event chain does not match thread head')
    return result
