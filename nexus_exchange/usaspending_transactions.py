"""Offline, bounded USAspending prime transaction observations; no authority."""
from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
import json
import re

MAX_BYTES = 2 * 1024 * 1024
PAGE_SIZE = 25
MAX_PAGES = 3


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError('duplicate JSON key')
        result[key] = value
    return result


def _number(value):
    if len(value) > 40 or not re.fullmatch(r'-?[0-9]+(?:\.[0-9]+)?', value):
        raise ValueError('unsupported numeric representation')
    return Decimal(value)


def _integer(value):
    if len(value) > 40:
        raise ValueError('integer too large')
    return int(value)


def _constant(value):
    raise ValueError('nonfinite JSON number')


def _identifier(value, pattern):
    if type(value) is not str or not re.fullmatch(pattern, value):
        raise ValueError('invalid transaction identifier or code')
    return value


def _cents(value):
    if value is None:
        return None
    if type(value) is not Decimal or value.copy_abs() > Decimal('999999999999999.99'):
        raise ValueError('invalid obligation')
    # Integer arithmetic avoids rounding and ambient decimal context.
    sign, digits, exponent = value.as_tuple()
    coefficient = int(''.join(map(str, digits)))
    if exponent < -2:
        coefficient, remainder = divmod(coefficient, 10 ** (-2 - exponent))
        if remainder:
            raise ValueError('sub-cent obligation')
    else:
        coefficient *= 10 ** (exponent + 2)
    return -coefficient if sign else coefficient


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=True).encode('ascii')).hexdigest()


def normalize_page(raw, *, award_id, retrieved_at, page):
    """Project an owned fixture page; award_id is caller scope, not response proof."""
    award_id = _identifier(award_id, r'CONT_AWD_[A-Za-z0-9_-]{1,240}')
    if type(retrieved_at) is not datetime or retrieved_at.utcoffset() is None:
        raise ValueError('aware retrieval time required')
    observed = retrieved_at.astimezone(timezone.utc)
    if type(page) is not int or not 1 <= page <= MAX_PAGES:
        raise ValueError('invalid page')
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_BYTES:
        raise ValueError('invalid page bytes')
    try:
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=_pairs,
                          parse_float=_number, parse_int=_integer, parse_constant=_constant)
    except (UnicodeError, RecursionError):
        raise ValueError('invalid page encoding or nesting') from None
    if type(data) is not dict:
        raise ValueError('invalid response')
    records, meta = data.get('results'), data.get('page_metadata')
    if type(records) is not list or len(records) > PAGE_SIZE or type(meta) is not dict:
        raise ValueError('invalid page shape')
    more = meta.get('hasNext')
    previous = page - 1 if page > 1 else None
    next_page = page + 1 if more is True else None
    if (type(meta.get('page')) is not int or meta['page'] != page or
            type(more) is not bool or meta.get('hasPrevious') is not (page > 1) or
            'next' not in meta or 'previous' not in meta or
            type(meta['next']) is not type(next_page) or meta['next'] != next_page or
            type(meta['previous']) is not type(previous) or meta['previous'] != previous or
            (more and len(records) != PAGE_SIZE)):
        raise ValueError('inconsistent pagination')
    page_hash = hashlib.sha256(raw).hexdigest()
    seen = set()
    transactions = []
    for row in records:
        if type(row) is not dict or 'federal_action_obligation' not in row or 'action_type' not in row:
            raise ValueError('missing transaction fields')
        tx = _identifier(row.get('id'), r'CONT_TX_[A-Za-z0-9_.-]{1,480}')
        kind = _identifier(row.get('type'), r'[A-D]')
        mod = _identifier(row.get('modification_number'), r'[A-Za-z0-9_.-]{1,128}')
        action = row['action_type']
        if action is not None:
            action = _identifier(action, r'[A-Za-z0-9]{1,8}')
        action_date = _identifier(row.get('action_date'), r'[0-9]{4}-[0-9]{2}-[0-9]{2}')
        if date.fromisoformat(action_date) > observed.date() or tx in seen:
            raise ValueError('future action or duplicate transaction')
        seen.add(tx)
        amount = row['federal_action_obligation']
        if type(amount) is int:
            amount = Decimal(amount)
        event = dict(award_id=award_id, transaction_id=tx, award_type=kind,
                     modification_number=mod, action_type=action, action_date=action_date,
                     obligation_cents=_cents(amount), currency='USD')
        event.update(key=_digest(['usaspending', award_id, tx]), revision_sha256=_digest(event),
                     page_sha256=page_hash, retrieved_at=observed.isoformat(), published_at=None,
                     source_url='https://www.usaspending.gov/award/' + award_id)
        transactions.append(event)
    return dict(format='nexus-usaspending-transactions-v1', award_id=award_id,
                retrieved_at=observed.isoformat(), page=page, has_next=more,
                truncated=more and page == MAX_PAGES, page_sha256=page_hash,
                transactions=sorted(transactions, key=lambda event: event['transaction_id']),
                external_authority=False, execution_eligible=False)


def normalize_batch(pages, *, award_id, retrieved_at):
    """Validate one bounded ordered fixture collection, not a provider snapshot.

    retrieved_at is the caller's shared observation timestamp, not a verified
    per-page receipt or publication time. No totals or authority are inferred.
    """
    if type(pages) not in (list, tuple) or not 1 <= len(pages) <= MAX_PAGES:
        raise ValueError('invalid page collection')
    pages = tuple(pages)
    receipts = []
    transactions = []
    seen = set()
    for number, raw in enumerate(pages, 1):
        report = normalize_page(raw, award_id=award_id, retrieved_at=retrieved_at,
                                page=number)
        more = report['has_next']
        rows = report['transactions']
        if number > 1 and not rows:
            raise ValueError('empty continuation page')
        if number < len(pages) and not more:
            raise ValueError('page after terminal response')
        if number == len(pages) and more and number < MAX_PAGES:
            raise ValueError('missing continuation page')
        for event in rows:
            if event['key'] in seen:
                raise ValueError('duplicate transaction across pages')
            seen.add(event['key'])
            transactions.append(event)
        receipts.append(dict(page=number, page_sha256=report['page_sha256'],
                             has_next=more, transaction_count=len(rows)))
    result = dict(format='nexus-usaspending-batch-v1', award_id=report['award_id'],
                  retrieved_at=report['retrieved_at'], pages=receipts,
                  coverage='page_cap_reached' if more else 'pagination_terminated',
                  transaction_count=len(transactions),
                  transactions=sorted(transactions, key=lambda event: event['transaction_id']),
                  snapshot_verified=False, external_authority=False, execution_eligible=False)
    result['batch_sha256'] = _digest(result)
    return result
