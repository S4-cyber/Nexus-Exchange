"""Bounded display-only projection of already validated saved scenario rows."""
from dataclasses import dataclass
from datetime import datetime
import re


@dataclass(frozen=True, slots=True)
class SavedPlanSummary:
    plan_id: str
    created_at: str
    compensation: str | None
    delivery_days: int | None

    def __post_init__(self):
        if type(self.plan_id) is not str or not re.fullmatch(r'[0-9a-f]{64}', self.plan_id):
            raise ValueError('invalid saved plan identity')
        stamp = self.created_at
        if type(stamp) is not str or not re.fullmatch(
                r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}\+00:00', stamp):
            raise ValueError('invalid saved plan timestamp')
        datetime.fromisoformat(stamp)
        amount = self.compensation
        if amount is not None and (type(amount) is not str or not re.fullmatch(
                r'(?:0|[1-9][0-9]{0,11})\.[0-9]{2}', amount)):
            raise ValueError('invalid assumed compensation')
        days = self.delivery_days
        if days is not None and (type(days) is not int or not 0 <= days <= 3650):
            raise ValueError('invalid assumed delivery days')


def summarize_saved_plan(row):
    """Use only canonical store data; never evaluate, approve or interpret it."""
    scenario = row['scenario']
    if scenario['currency'] != 'USD':
        raise ValueError('unsupported scenario currency')
    return SavedPlanSummary(row['plan_id'], row['created_at'], scenario['compensation'],
                            scenario['delivery_days'])


def plan_choices(rows):
    """Return parallel exact identities and unique, bounded local labels."""
    if type(rows) is not tuple or len(rows) > 100 or any(type(row) is not SavedPlanSummary for row in rows):
        raise ValueError('invalid saved plan summary list')
    ids = tuple(row.plan_id for row in rows)
    if len(set(ids)) != len(ids):
        raise ValueError('duplicate saved plan identity')
    labels = []
    for index, row in enumerate(rows, 1):
        amount = 'compensation unknown' if row.compensation is None else 'USD ' + row.compensation + ' assumed'
        days = 'delivery unknown' if row.delivery_days is None else str(row.delivery_days) + 'd delivery'
        labels.append(f'{index}. {row.created_at[:10]} | {amount} | {days}')
    return ids, tuple(labels)
