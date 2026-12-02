"""Internal, recipient-free inquiry preview from a fresh trusted corporate review.

No external text, assumed prices, contact details or document content enter the
body. Hashes bind local history, not identity or authority. The RuntimeGuard
must obtain the review itself and enforce consent, owner and halt checks.
"""
from hashlib import sha256
import json
import re

_TOP_FLAGS = ('history_used_for_scoring', 'current_decision', 'independently_verified',
              'external_authority', 'dispatch_enabled', 'execution_eligible', 'release_eligible')
_PACKET_FLAGS = ('independently_verified', 'commercial_facts_verified',
                 'independent_reviewer_authenticated', 'release_eligible', 'execution_eligible',
                 'external_authority', 'dispatch_enabled')
_TOPICS = (
    ('pricing', ('compensation', 'cost:platform_fees', 'cost:software', 'cost:materials',
                 'cost:subcontracting', 'cost:taxes', 'cost:deposits', 'cost:other'),
     'Could you clarify the pricing structure, currency, fees, taxes and quote validity?'),
    ('delivery', ('delivery_days', 'preparation_days', 'preparation_hours', 'delivery_start',
                  'delivery_deadline'),
     'Could you clarify availability, preparation requirements, lead time and delivery terms?'),
    ('payment', ('probability_payment_given_delivery_bps', 'payment_days_after_delivery'),
     'Could you clarify payment terms, invoicing requirements and applicable conditions?'),
    ('capacity', ('probability_delivery_bps', 'labor_hours'),
     'Could you clarify capacity, qualifications and any constraints on fulfillment?'),
)
_FIELDS = frozenset(field for _, fields, _ in _TOPICS for field in fields)


def _pin(value):
    if type(value) is not str or re.fullmatch('[0-9a-f]{64}', value) is None:
        raise ValueError('invalid inquiry identity')
    return value


def _digest(value):
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=True,
                         separators=(',', ':'), allow_nan=False).encode('ascii')
    if len(encoded) > 65536:
        raise ValueError('inquiry context exceeds byte budget')
    return sha256(encoded).hexdigest()


def _sealed(value, key, flags):
    if (type(value) is not dict or any(value.get(flag) is not False for flag in flags)
            or _pin(value.get(key)) != _digest({k: v for k, v in value.items() if k != key})):
        raise ValueError('inquiry context integrity or authority mismatch')
    return value


def _field_set(values):
    if (type(values) is not list or len(values) > len(_FIELDS)
            or any(type(v) is not str or v not in _FIELDS for v in values)
            or len(set(values)) != len(values)):
        raise ValueError('invalid inquiry assumption fields')
    return set(values)


def prepare_corporate_inquiry(context, *, plan_id, supplier_key):
    """Pure projection; never treat a supplied digest as authentication.

    The body asks every question even when a reference is recorded. The
    internal review order highlights unknown and unsupported assumptions.
    """
    _pin(plan_id)
    _pin(supplier_key)
    try:
        context = _sealed(context, 'context_sha256', _TOP_FLAGS)
        packet = _sealed(context['council'], 'packet_sha256', _PACKET_FLAGS)
        corporate, scope = context['corporate'], packet['scope']
        if (context['format'] != 'nexus-council-corporate-context-v1'
                or packet['format'] != 'nexus-council-context-v1' or packet['level'] != 'evidence'
                or packet['classification'] != 'UNVERIFIED_LOCAL_RESEARCH_DATA'
                or context['plan_id'] != plan_id or packet['plan_id'] != plan_id
                or corporate['supplier_key'] != supplier_key or scope['source'] != 'uk_contracts'
                or _pin(scope['lead_key']) != corporate['scout_key']
                or _pin(scope['observation_sha256']) != corporate['scout_sha256']):
            raise ValueError('inquiry context scope mismatch')
        profile_revision = _pin(scope['profile_revision'])
        _pin(context['current_scope_sha256'])
        _pin(corporate['response_sha256'])
        data = packet['data']
        unknown = _field_set(data['review']['unknown_fields'])
        missing = _field_set(data['review']['missing_reference_fields'])
        refs = data['evidence']
        if type(refs) is not dict or set(refs) != _FIELDS:
            raise ValueError('invalid inquiry evidence fields')
        identities = []
        for row in refs.values():
            if type(row) is not list or len(row) > 3:
                raise ValueError('invalid inquiry reference count')
            identities.extend(_pin(value) for value in row)
        if (len(set(identities)) != len(identities) or not unknown <= missing
                or missing != {field for field, row in refs.items() if not row}):
            raise ValueError('inquiry reference coverage mismatch')
    except (KeyError, TypeError, OverflowError, RecursionError) as exc:
        raise ValueError('invalid corporate inquiry context') from exc

    ranked = []
    for index, (topic, fields, question) in enumerate(_TOPICS):
        priority = 0 if unknown.intersection(fields) else 1 if missing.intersection(fields) else 2
        state = ('UNKNOWN_ASSUMPTION', 'MISSING_REFERENCE', 'REFERENCES_UNVERIFIED')[priority]
        ranked.append((priority, index, dict(topic=topic, state=state), question))
    ranked.sort()
    body = '\n'.join(['DRAFT ONLY - internal inquiry preview; recipient not verified.',
        'Please clarify whether there is a current opportunity and what requirements apply.',
        'Please confirm the appropriate organization and authorized contact for any future inquiry.',
        *(row[3] for row in ranked),
        'This is an inquiry only, not an order, acceptance, or commitment.'])
    payload = dict(format='nexus-corporate-inquiry-preview-v1', plan_id=plan_id,
        supplier_key=supplier_key, profile_revision=profile_revision,
        context_sha256=context['context_sha256'], recipient=None, body=body,
        review=[row[2] for row in ranked], historical_only=True, draft_only=True,
        external_authority=False, send_enabled=False, recipient_verified=False,
        execution_eligible=False, independently_verified=False, current_decision=False)
    return dict(payload, preview_sha256=_digest(payload))


def render_corporate_inquiry_preview(value, *, plan_id, supplier_key):
    """Render only canonical, held inquiry text for the selected local scope."""
    flags = ('external_authority', 'send_enabled', 'recipient_verified',
             'execution_eligible', 'independently_verified', 'current_decision')
    keys = {'format', 'plan_id', 'supplier_key', 'profile_revision', 'context_sha256',
            'recipient', 'body', 'review', 'historical_only', 'draft_only',
            'preview_sha256', *flags}
    _pin(plan_id)
    _pin(supplier_key)
    if (type(value) is not dict or set(value) != keys
            or value['format'] != 'nexus-corporate-inquiry-preview-v1'
            or value['plan_id'] != plan_id or value['supplier_key'] != supplier_key
            or value['recipient'] is not None or value['historical_only'] is not True
            or value['draft_only'] is not True or any(value[f] is not False for f in flags)):
        raise ValueError('invalid held inquiry preview')
    _pin(value['profile_revision'])
    _pin(value['context_sha256'])
    states = ('UNKNOWN_ASSUMPTION', 'MISSING_REFERENCE', 'REFERENCES_UNVERIFIED')
    topics = tuple(row[0] for row in _TOPICS)
    rows = value['review']
    if type(rows) is not list or len(rows) != len(topics):
        raise ValueError('invalid inquiry review')
    order = []
    for row in rows:
        if (type(row) is not dict or set(row) != {'topic', 'state'}
                or type(row['topic']) is not str or row['topic'] not in topics
                or type(row['state']) is not str or row['state'] not in states):
            raise ValueError('invalid inquiry review')
        order.append((states.index(row['state']), topics.index(row['topic'])))
    if len({index for _, index in order}) != len(topics) or order != sorted(order):
        raise ValueError('invalid inquiry review order')
    body = '\n'.join(['DRAFT ONLY - internal inquiry preview; recipient not verified.',
        'Please clarify whether there is a current opportunity and what requirements apply.',
        'Please confirm the appropriate organization and authorized contact for any future inquiry.',
        *(_TOPICS[index][2] for _, index in order),
        'This is an inquiry only, not an order, acceptance, or commitment.'])
    if type(value['body']) is not str or value['body'] != body:
        raise ValueError('noncanonical inquiry text')
    _sealed(value, 'preview_sha256', flags)
    return body
