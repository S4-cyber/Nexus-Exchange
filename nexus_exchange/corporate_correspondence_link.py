"""Join independently validated local records; never authenticate a party.

The owner runtime must obtain the inquiry, exact selected supplier declaration,
and canonical stored draft/recipient/thread itself. This projection checks their
shared identity and emits only local handles, not recipient data or authority.
"""
from hashlib import sha256
import json
import re

from .corporate_thread_events import project_events, validate_thread_root


def _pin(value):
    if type(value) is not str or re.fullmatch('[0-9a-f]{64}', value) is None:
        raise ValueError('invalid correspondence linkage identity')
    return value


def link_history(*, inquiry, observation_sha256, supplier_profile_sha256,
                 supplier_name, draft_id, recipient_id, snapshot, review_scope_sha256):
    """Project an exact historical match from trusted, validated records."""
    _pin(draft_id)
    _pin(recipient_id)
    _pin(observation_sha256)
    _pin(supplier_profile_sha256)
    _pin(review_scope_sha256)
    try:
        draft, recipient, thread = (snapshot[k] for k in ('draft', 'recipient', 'thread'))
        request = draft['request']
        supplier = request['supplier']
        key = sha256(json.dumps([supplier['scheme'], supplier['identifier']],
            ensure_ascii=True, separators=(',', ':')).encode('ascii')).hexdigest()
        plan_id = _pin(inquiry['plan_id'])
        revision = _pin(inquiry['profile_revision'])
        if (draft['draft_id'] != draft_id or key != _pin(inquiry['supplier_key'])
                or request['plan_id'] != plan_id or request['profile_revision'] != revision
                or request['observation_sha256'] != observation_sha256
                or request['supplier_profile_sha256'] != supplier_profile_sha256
                or recipient['recipient_id'] != recipient_id
                or recipient['scope'] != dict(plan_id=plan_id, draft_id=draft_id,
                    supplier=supplier, supplier_profile_sha256=supplier_profile_sha256)
                or recipient['recipient']['organization_name'] != supplier_name
                or thread['draft_id'] != draft_id or thread['recipient_id'] != recipient_id):
            raise ValueError('correspondence outside exact selected scope')
        validate_thread_root(thread['thread_id'], draft_id, recipient_id, thread['created_at'])
        result = dict(format='nexus-corporate-correspondence-link-v1', plan_id=plan_id,
            profile_revision=revision, observation_sha256=observation_sha256,
            supplier_key=key, supplier_profile_sha256=supplier_profile_sha256,
            review_scope_sha256=review_scope_sha256,
            context_sha256=_pin(inquiry['context_sha256']),
            preview_sha256=_pin(inquiry['preview_sha256']), draft_id=draft_id,
            recipient_id=recipient_id, thread_id=_pin(thread['thread_id']),
            thread_head_sha256=_pin(thread['head_sha256']),
            thread_created_at=thread['created_at'], events=project_events(thread['thread_id'],
                thread['head_sha256'], thread['created_at'], thread['events']), historical_only=True,
            draft_only=True, external_authority=False, send_enabled=False,
            recipient_verified=False, delivery_verified=False, reply_authenticated=False,
            inquiry_saved_as_rfq=False, independently_verified=False,
            execution_eligible=False, current_decision=False)
    except (KeyError, TypeError, UnicodeError) as exc:
        raise ValueError('missing or malformed correspondence linkage') from exc
    digest = sha256(json.dumps(result, sort_keys=True, ensure_ascii=True,
        separators=(',', ':')).encode('ascii')).hexdigest()
    return dict(result, linkage_sha256=digest)
