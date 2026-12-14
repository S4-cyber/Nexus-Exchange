"""Offline, hypothetical qualification bundle coverage; no authority or revenue forecast."""
import re

_MAX_ROWS = 24
_MAX_REQUIREMENTS = 12
_MAX_COST = 10**12  # cents per component
_SLUG = re.compile(r'[a-z0-9][a-z0-9-]{0,63}')
_ERROR = 'Invalid hypothetical qualification bundle.'


def _require(condition):
    if not condition:
        raise ValueError(_ERROR)


def _slug(value):
    return type(value) is str and _SLUG.fullmatch(value) is not None


def _key(value):
    _require(type(value) is tuple and len(value) == 3 and all(_slug(v) for v in value))
    return value


def _cost(value):
    _require(type(value) is int and 0 <= value <= _MAX_COST)
    return value


def estimate_bundle(rows, acquisitions, *, halted=None):
    """Estimate first-year costs and gap coverage on one trusted entity projection.

    Rows are compact, historical pending proposal projections, not verified
    demand. Every missing requirement must be hypothetically covered before a
    scope is counted as newly matched. Costs are owner-supplied USD cents;
    they are neither validated fees nor financial commitments. The caller
    must select one entity and use a current validated registry projection.
    """
    if halted is not False:
        raise PermissionError('Qualification simulation halted or state unknown.')
    _require(type(rows) is list and len(rows) <= _MAX_ROWS)
    _require(type(acquisitions) is list and len(acquisitions) <= _MAX_REQUIREMENTS)
    by_lead = {}
    for row in rows:
        _require(type(row) is dict and set(row) == {'id', 'status', 'proposed_uncovered'})
        identifier = row['id']
        _require(_slug(identifier) and identifier not in by_lead and row['status'] == 'REVIEW_REQUIRED')
        gaps = row['proposed_uncovered']
        _require(type(gaps) is list and len(gaps) <= _MAX_REQUIREMENTS)
        keys = {_key(key) for key in gaps}
        _require(len(keys) == len(gaps))
        by_lead[identifier] = keys
    available = set().union(*by_lead.values())
    selected = set()
    initial = annual = 0
    for item in acquisitions:
        _require(type(item) is dict and set(item) == {'requirement', 'upfront_usd_cents', 'annual_usd_cents'})
        key = _key(item['requirement'])
        _require(key in available and key not in selected)
        selected.add(key)
        initial += _cost(item['upfront_usd_cents'])
        annual += _cost(item['annual_usd_cents'])
    already = newly = partial = remaining = 0
    for gaps in by_lead.values():
        if not gaps:
            already += 1
        elif gaps <= selected:
            newly += 1
        else:
            remaining += 1
            partial += int(bool(gaps & selected))
    return dict(scope_count=len(by_lead), already_matched_scopes=already,
                newly_fully_matched_scopes=newly, partially_matched_scopes=partial,
                remaining_unmatched_scopes=remaining, acquisition_count=len(selected),
                upfront_usd_cents=initial, annual_usd_cents=annual,
                first_year_usd_cents=initial + annual, verified_requirements=False,
                external_authority=False)


def estimate_registry_bundle(current, entity, today, acquisitions, *, halted=None):
    """Recompute hypothetical coverage for one entity from its validated registry.

    This read-only adapter uses current owner-review matches, not issuer
    authentication. It returns aggregate research counts and assumed costs,
    never an authority grant, acquisition request or revenue estimate.
    """
    if halted is not False:
        raise PermissionError('Qualification simulation halted or state unknown.')
    _require(_slug(entity))
    from .licensing import validate, project
    validate(current)
    ids = {row['id'] for row in current['opportunities'] if row['entity'] == entity}
    _require(bool(ids))
    view = project(current, today, halted=halted)
    rows = [{key: row[key] for key in ('id', 'status', 'proposed_uncovered')}
            for row in view['opportunities'] if row['id'] in ids and 'proposed_uncovered' in row]
    return estimate_bundle(rows, acquisitions, halted=halted)
