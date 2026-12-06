"""Offline, assumption-only economics for a prospective research deliverable."""
from dataclasses import dataclass, field

from .revenue_discovery import planning_sources

_MAX_CENTS = 10**12
_MAX_DAYS = 3660
_FIELDS = frozenset({'source_id', 'fee_cents', 'cost_cents', 'upfront_cash_cents',
                     'available_cash_cents', 'payment_days'})


def _integer(value, maximum):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError('invalid bounded nonnegative integer')
    return value


def _interval(value, maximum):
    if value is None:
        return None
    if type(value) not in (list, tuple) or len(value) != 2:
        raise ValueError('expected bounded interval or unknown')
    low, high = (_integer(v, maximum) for v in value)
    if low > high:
        raise ValueError('reversed interval')
    return (low, high)


@dataclass(frozen=True, slots=True)
class ServiceScenario:
    source_id: str
    fee_cents: tuple[int, int] | None
    cost_cents: tuple[int, int] | None
    upfront_cash_cents: tuple[int, int] | None
    available_cash_cents: int | None
    contribution_cents: tuple[int, int] | None
    cash_shortfall_cents: tuple[int, int] | None
    payment_days: tuple[int, int] | None
    unknown_inputs: tuple[str, ...]
    economic_status: str
    cash_status: str
    demand_verified: bool = field(default=False, init=False)
    terms_verified: bool = field(default=False, init=False)
    eligibility_verified: bool = field(default=False, init=False)
    execution_authority: bool = field(default=False, init=False)


def evaluate_service_scenario(raw):
    """Evaluate USD-cent bounds for one hypothetical fixed-fee service.

    Cost is total modeled delivery expense (including estimated labor); upfront
    cash is a separately supplied peak prepayment cash requirement, not an
    additional expense. Results are conditional on payment and assumptions,
    not expected profit, actual liquidity, a quotation or a readiness decision.
    Unknown inputs are explicit None. No probabilities or outside data inferred.
    """
    if type(raw) is not dict or set(raw) != _FIELDS:
        raise ValueError('invalid scenario schema')
    source = raw['source_id']
    if type(source) is not str or source not in {
            row.source_id for row in planning_sources(zero_capital_service_only=True)}:
        raise ValueError('not a research service source')
    fee = _interval(raw['fee_cents'], _MAX_CENTS)
    cost = _interval(raw['cost_cents'], _MAX_CENTS)
    upfront = _interval(raw['upfront_cash_cents'], _MAX_CENTS)
    budget = raw['available_cash_cents']
    if budget is not None:
        budget = _integer(budget, _MAX_CENTS)
    days = _interval(raw['payment_days'], _MAX_DAYS)
    contribution = None
    economics = 'unknown'
    if fee is not None and cost is not None:
        contribution = (fee[0] - cost[1], fee[1] - cost[0])
        if contribution[0] > 0:
            economics = 'positive_range'
        elif contribution[1] < 0:
            economics = 'negative_range'
        else:
            economics = 'nonpositive_possible'
    shortfall = None
    cash = 'unknown'
    if upfront is not None and budget is not None:
        shortfall = (max(0, upfront[0] - budget), max(0, upfront[1] - budget))
        if shortfall[0] > 0:
            cash = 'shortfall_certain'
        elif shortfall[1] > 0:
            cash = 'shortfall_possible'
        else:
            cash = 'within_assumed_budget'
    return ServiceScenario(source, fee, cost, upfront, budget, contribution, shortfall, days,
                           tuple(sorted(k for k in _FIELDS if raw[k] is None)),
                           economics, cash)
