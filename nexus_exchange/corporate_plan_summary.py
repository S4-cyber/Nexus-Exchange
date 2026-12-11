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
    assumed_cost_total: str | None = None
    unknown_financial_inputs: int | None = None
    reference_coverage: tuple[int, int] | None = None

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


        count = self.unknown_financial_inputs
        total = self.assumed_cost_total
        if count is not None and (type(count) is not int or not 0 <= count <= 13):
            raise ValueError('invalid financial omission count')
        if total is not None and (count is None or count > 6 or type(total) is not str
                or not re.fullmatch(r'(?:0|[1-9][0-9]{0,12})\.[0-9]{2}', total)
                or int(total.replace('.', '')) > 699999999999993):
            raise ValueError('invalid assumed cost total')
        if count == 0 and total is None:
            raise ValueError('complete financial inputs require a cost total')
        coverage = self.reference_coverage
        if coverage is not None and (type(coverage) is not tuple or len(coverage) != 2
                or any(type(n) is not int for n in coverage)
                or not 0 <= coverage[0] <= coverage[1] == 17):
            raise ValueError('invalid assumption reference coverage')


_COSTS = ('platform_fees', 'software', 'materials', 'subcontracting', 'taxes', 'deposits', 'other')
_QUANTITIES = {'delivery_days': 3650, 'payment_days_after_delivery': 3650,
               'probability_delivery_bps': 10000, 'probability_payment_given_delivery_bps': 10000,
               'labor_hours': 87600}


def _cents(value):
    if value is None:
        return None
    if type(value) is not str or not re.fullmatch(r'(?:0|[1-9][0-9]{0,11})\.[0-9]{2}', value):
        raise ValueError('invalid canonical assumed amount')
    return int(value.replace('.', ''))


def summarize_saved_plan(row, *, reference_coverage=None):
    """Project canonical inputs and optional validated local reference counts only."""
    scenario = row['scenario']
    if (type(scenario) is not dict or set(scenario) != {'currency', 'compensation', 'costs', *_QUANTITIES}
            or scenario['currency'] != 'USD'):
        raise ValueError('invalid canonical USD scenario')
    costs = scenario['costs']
    if type(costs) is not dict or set(costs) != set(_COSTS):
        raise ValueError('all assumed cost categories required')
    amounts = tuple(_cents(costs[key]) for key in _COSTS)
    fee = _cents(scenario['compensation'])
    quantities = tuple(scenario[key] for key in _QUANTITIES)
    for value, maximum in zip(quantities, _QUANTITIES.values()):
        if value is not None and (type(value) is not int or not 0 <= value <= maximum):
            raise ValueError('invalid canonical financial quantity')
    unknown = sum(value is None for value in (fee, *quantities, *amounts))
    total = None
    if None not in amounts:
        dollars, cents = divmod(sum(amounts), 100)
        total = f'{dollars}.{cents:02d}'
    return SavedPlanSummary(row['plan_id'], row['created_at'], scenario['compensation'],
                            scenario['delivery_days'], total, unknown, reference_coverage)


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


def comparison_text(rows):
    """Bounded read-only comparison in discovery order; never rank or select."""
    _, labels = plan_choices(rows)
    lines = ['HISTORICAL SCENARIO COMPARISON — ALL COMMERCIAL ACTIONS HELD',
             'No ranking, verified quotes or revenue forecasts. References are not verified facts.']
    for row, label in zip(rows, labels):
        lines.append(label)
        if row.unknown_financial_inputs is None:
            financial = 'financial input detail unavailable'
        else:
            cost = ('assumed cost total unknown' if row.assumed_cost_total is None
                    else 'USD ' + row.assumed_cost_total + ' assumed costs')
            financial = f'{cost}; {row.unknown_financial_inputs}/13 financial inputs unknown'
        coverage = row.reference_coverage
        refs = ('reference coverage unavailable' if coverage is None else
                f'{coverage[0]}/{coverage[1]} assumptions have recorded references (unverified)')
        lines.append('  ' + financial + '; ' + refs)
    return '\n'.join(lines)
