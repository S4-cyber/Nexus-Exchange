"""Bounded, offline observation history; never a complete award snapshot."""
from collections import Counter
from copy import deepcopy
from datetime import date, datetime, timezone
import json

from .usaspending_transactions import (
    MAX_PAGES, PAGE_SIZE, _digest, _identifier, normalize_batch,
)

MAX_HISTORY_BYTES = 48 * 1024
MAX_BATCHES = 32
_AWARD = r'CONT_AWD_[A-Za-z0-9_-]{1,240}'
_HASH = r'[0-9a-f]{64}'
_EVENT = set('award_id transaction_id award_type modification_number action_type action_date obligation_cents currency'.split())
_PROVENANCE = set('key revision_sha256 page_sha256 retrieved_at published_at source_url'.split())
_BATCH = set('format award_id retrieved_at pages coverage transaction_count transactions snapshot_verified external_authority execution_eligible batch_sha256'.split())


def _shape(value, fields):
    if type(value) is not dict or set(value) != fields:
        raise ValueError('invalid history schema')


def _stamp(value):
    if type(value) is not str or len(value) > 32:
        raise ValueError('invalid observation timestamp')
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None or stamp.astimezone(timezone.utc).isoformat() != value:
        raise ValueError('invalid observation timestamp')
    return stamp


def _validate_batch(batch):
    _shape(batch, _BATCH)
    award = _identifier(batch['award_id'], _AWARD)
    stamp = _stamp(batch['retrieved_at'])
    if (batch['format'] != 'nexus-usaspending-batch-v1' or
            any(batch[k] is not False for k in ('snapshot_verified', 'external_authority', 'execution_eligible'))):
        raise ValueError('invalid history authority')
    pages, events = batch['pages'], batch['transactions']
    if (type(pages) is not list or not 1 <= len(pages) <= MAX_PAGES or
            type(events) is not list or len(events) > MAX_PAGES * PAGE_SIZE or
            type(batch['transaction_count']) is not int or batch['transaction_count'] != len(events)):
        raise ValueError('invalid history count')
    expected = Counter()
    for number, page in enumerate(pages, 1):
        _shape(page, {'page', 'page_sha256', 'has_next', 'transaction_count'})
        pin = _identifier(page['page_sha256'], _HASH)
        count, more = page['transaction_count'], page['has_next']
        if (pin in expected or type(page['page']) is not int or page['page'] != number or
                type(count) is not int or not 0 <= count <= PAGE_SIZE or
                type(more) is not bool or (number > 1 and not count) or
                (more and count != PAGE_SIZE) or (number < len(pages) and not more) or
                (number == len(pages) and more and number < MAX_PAGES)):
            raise ValueError('invalid history pagination')
        expected[pin] = count
    if batch['coverage'] != ('page_cap_reached' if more else 'pagination_terminated'):
        raise ValueError('invalid history coverage')
    actual, previous = Counter(), ''
    for event in events:
        _shape(event, _EVENT | _PROVENANCE)
        tx = _identifier(event['transaction_id'], r'CONT_TX_[A-Za-z0-9_.-]{1,480}')
        _identifier(event['award_type'], r'[A-D]')
        _identifier(event['modification_number'], r'[A-Za-z0-9_.-]{1,128}')
        if event['action_type'] is not None:
            _identifier(event['action_type'], r'[A-Za-z0-9]{1,8}')
        action_date = _identifier(event['action_date'], r'[0-9]{4}-[0-9]{2}-[0-9]{2}')
        amount = event['obligation_cents']
        pin = _identifier(event['page_sha256'], _HASH)
        if (tx <= previous or event['award_id'] != award or event['currency'] != 'USD' or
                event['retrieved_at'] != batch['retrieved_at'] or event['published_at'] is not None or
                event['source_url'] != 'https://www.usaspending.gov/award/' + award or
                date.fromisoformat(action_date) > stamp.date() or
                (amount is not None and (type(amount) is not int or abs(amount) > 99999999999999999)) or
                pin not in expected or event['key'] != _digest(['usaspending', award, tx]) or
                event['revision_sha256'] != _digest({k: event[k] for k in _EVENT})):
            raise ValueError('invalid history transaction')
        previous = tx
        actual[pin] += 1
    if any(actual[p] != count for p, count in expected.items()):
        raise ValueError('invalid history page counts')
    if batch['batch_sha256'] != _digest({k: batch[k] for k in _BATCH - {'batch_sha256'}}):
        raise ValueError('invalid history batch digest')
    return stamp


def validate_history(state):
    _shape(state, {'format', 'batches'})
    batches = state['batches']
    if (state['format'] != 'nexus-usaspending-history-v1' or type(batches) is not list or
            len(batches) > MAX_BATCHES):
        raise ValueError('invalid history capacity or format')
    latest = {}
    for batch in batches:
        stamp = _validate_batch(batch)
        award = batch['award_id']
        if award in latest and stamp <= latest[award]:
            raise ValueError('nonmonotonic observation history')
        latest[award] = stamp
    if len(json.dumps(state, allow_nan=False).encode('utf-8')) > MAX_HISTORY_BYTES:
        raise ValueError('history capacity review required')
    return state


def append_observation(state, pages, *, award_id, retrieved_at):
    """Pure update from raw fixture pages. Exact replays are idempotent."""
    if state is None:
        state = dict(format='nexus-usaspending-history-v1', batches=[])
    result = deepcopy(validate_history(state))
    batch = normalize_batch(pages, award_id=award_id, retrieved_at=retrieved_at)
    if any(old['batch_sha256'] == batch['batch_sha256'] for old in result['batches']):
        return result
    result['batches'].append(batch)
    return validate_history(result)


def history_for(state, *, award_id):
    """Exact award scope; absence is not deletion or evidence of completeness."""
    _identifier(award_id, _AWARD)
    batches = [b for b in validate_history(state)['batches'] if b['award_id'] == award_id]
    return deepcopy(dict(award_id=award_id, observations=[{k: v for k, v in b.items() if k != 'transactions'} for b in batches],
                         transactions=[dict(event, batch_sha256=b['batch_sha256']) for b in batches for event in b['transactions']],
                         snapshot_verified=False, external_authority=False, execution_eligible=False))
