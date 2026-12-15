"""Bounded discovery over trusted, read-only Operator history adapters."""
from hashlib import sha256
import json

from .corporate_correspondence_link import _pin, link_history

MAX_HISTORY = 100


def _rows(page, limit):
    if (type(page) is not dict or page.get('truncated') is not False
            or type(page.get('rows')) is not list or len(page['rows']) > limit):
        raise ValueError('incomplete or malformed correspondence history')
    return page['rows']


def discover_history(adapter, *, inquiry, observation_sha256,
                     supplier_profile_sha256, supplier_name, review_scope_sha256):
    """Return exact held links, never a partial list or an automatic selection.

    The caller supplies independently validated current scope and a trusted
    local adapter. At most 100 drafts and 100 recipient records are inspected
    per scan; only exact pinned drafts may trigger recipient/thread reads.
    Missing threads are normal; malformed or truncated history fails closed.
    The caller must independently repeat the scan and revalidate any selection.
    """
    _pin(observation_sha256)
    _pin(supplier_profile_sha256)
    _pin(review_scope_sha256)
    try:
        for key in ('plan_id', 'profile_revision', 'supplier_key',
                    'context_sha256', 'preview_sha256'):
            _pin(inquiry[key])
        plan = inquiry['plan_id']
        drafts = _rows(adapter.history_list(plan, limit=MAX_HISTORY), MAX_HISTORY)
        remaining = MAX_HISTORY
        seen_drafts = set()
        results = []
        for row in drafts:
            draft = row['draft']
            draft_id = _pin(draft['draft_id'])
            request = draft['request']
            if draft_id in seen_drafts or request['plan_id'] != plan:
                raise ValueError('duplicate or out-of-plan draft history')
            seen_drafts.add(draft_id)
            if (request['profile_revision'] != inquiry['profile_revision']
                    or request['observation_sha256'] != observation_sha256
                    or request.get('supplier_profile_sha256') != supplier_profile_sha256):
                continue
            supplier = request['supplier']
            key = sha256(json.dumps([supplier['scheme'], supplier['identifier']],
                ensure_ascii=True, separators=(',', ':')).encode('ascii')).hexdigest()
            if key != inquiry['supplier_key']:
                continue
            recipients = _rows(adapter.recipient_history(plan, draft_id,
                limit=max(1, remaining)), remaining)
            remaining -= len(recipients)
            seen_recipients = set()
            for record in recipients:
                recipient = record['candidate']
                recipient_id = _pin(recipient['recipient_id'])
                if recipient_id in seen_recipients:
                    raise ValueError('duplicate recipient history')
                seen_recipients.add(recipient_id)
                thread = adapter.thread_history(plan, draft_id, recipient_id)
                if thread is None:
                    continue
                results.append(link_history(inquiry=inquiry,
                    observation_sha256=observation_sha256,
                    supplier_profile_sha256=supplier_profile_sha256,
                    supplier_name=supplier_name, review_scope_sha256=review_scope_sha256,
                    draft_id=draft_id,
                    recipient_id=recipient_id,
                    snapshot=dict(draft=draft, recipient=recipient, thread=thread)))
        return tuple(sorted(results, key=lambda row: (row['draft_id'], row['recipient_id'])))
    except (KeyError, TypeError, UnicodeError) as exc:
        raise ValueError('malformed correspondence discovery scope') from exc
