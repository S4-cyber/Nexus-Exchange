"""Validate and label held correspondence projections for the native workspace."""
from hashlib import sha256
import json
import re

from .corporate_thread_events import project_events, validate_thread_root

_PINS = ('plan_id', 'profile_revision', 'observation_sha256', 'supplier_key',
         'supplier_profile_sha256', 'review_scope_sha256', 'context_sha256', 'preview_sha256', 'draft_id',
         'recipient_id', 'thread_id', 'thread_head_sha256', 'linkage_sha256')
_TRUE = ('historical_only', 'draft_only')
_FALSE = ('external_authority', 'send_enabled', 'recipient_verified', 'delivery_verified',
          'reply_authenticated', 'inquiry_saved_as_rfq', 'independently_verified',
          'execution_eligible', 'current_decision')
_FIELDS = frozenset(('format', 'thread_created_at', 'events', *_PINS, *_TRUE, *_FALSE))


def validate_history_link(row, *, plan_id, supplier_key):
    if (type(row) is not dict or set(row) != _FIELDS
            or row['format'] != 'nexus-corporate-correspondence-link-v1'
            or any(type(row[k]) is not str or re.fullmatch('[0-9a-f]{64}', row[k]) is None for k in _PINS)
            or any(row[k] is not True for k in _TRUE)
            or any(row[k] is not False for k in _FALSE)
            or row['plan_id'] != plan_id or row['supplier_key'] != supplier_key):
        raise ValueError('invalid held correspondence projection')
    validate_thread_root(row['thread_id'], row['draft_id'], row['recipient_id'], row['thread_created_at'])
    events = project_events(row['thread_id'], row['thread_head_sha256'],
                            row['thread_created_at'], row['events'])
    payload = {k: v for k, v in row.items() if k != 'linkage_sha256'}
    digest = sha256(json.dumps(payload, sort_keys=True, ensure_ascii=True,
        separators=(',', ':')).encode('ascii')).hexdigest()
    if digest != row['linkage_sha256']:
        raise ValueError('invalid correspondence projection digest')
    return dict(row, events=events)


def history_choices(rows, *, plan_id, supplier_key):
    if type(rows) is not tuple or len(rows) > 100:
        raise ValueError('invalid correspondence candidate list')
    records = tuple(validate_history_link(row, plan_id=plan_id, supplier_key=supplier_key) for row in rows)
    pairs = {(row['draft_id'], row['recipient_id']) for row in records}
    threads = {row['thread_id'] for row in records}
    scopes = {tuple(row[k] for k in _PINS[:8]) for row in records}
    if len(pairs) != len(records) or len(threads) != len(records) or len(scopes) > 1:
        raise ValueError('ambiguous correspondence candidate list')
    labels = tuple(f"{i}. RFQ {row['draft_id'][:10]} / recipient {row['recipient_id'][:10]} / {len(row['events'])} local events (unverified)"
                   for i, row in enumerate(records, 1))
    return records, labels


def same_history_selection(original, current, *, plan_id, supplier_key):
    """Compare stable scope and thread pins, not clock-dependent inquiry digests."""
    original = validate_history_link(original, plan_id=plan_id, supplier_key=supplier_key)
    current = validate_history_link(current, plan_id=plan_id, supplier_key=supplier_key)
    transient = {'context_sha256', 'preview_sha256', 'linkage_sha256'}
    return all(original[k] == current[k] for k in _FIELDS - transient)


def render_history_events(row, *, plan_id, supplier_key):
    checked = validate_history_link(row, plan_id=plan_id, supplier_key=supplier_key)
    lines = ['HISTORICAL CORRESPONDENCE — NO SENDING AUTHORITY',
             'Local metadata only; no delivery or reply authenticated.',
             'Thread created: ' + checked['thread_created_at'],
             'Thread head: ' + checked['thread_head_sha256'],
             f"Retained events: {len(checked['events'])}"]
    for event in checked['events']:
        lines.extend(('', f"{event['sequence']}. {event['kind']} — {event['recorded_at']}",
                      'Evidence fingerprint: ' + event['evidence_reference'],
                      'Event digest: ' + event['event_sha256']))
    if not checked['events']:
        lines.append('No local events recorded.')
    lines.extend(('', 'Fingerprints are not proof of source authenticity. All actions held.'))
    return '\n'.join(lines)
