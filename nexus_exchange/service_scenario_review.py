"""Offline Council review preparation; reference coverage is not verification."""
from dataclasses import dataclass, field
import hashlib
import json

from .evidence import parse_reference, verify_reference, _permit
from .governor import Action, decide
from .service_scenarios import ServiceScenario, evaluate_service_scenario

_ASSUMPTIONS = ('fee_cents', 'cost_cents', 'upfront_cash_cents',
                'available_cash_cents', 'payment_days')
REVIEW_FIELDS = _ASSUMPTIONS + ('demand', 'terms', 'eligibility')
MAX_PER_FIELD = 3


@dataclass(frozen=True, slots=True)
class ServiceReference:
    scope_sha256: str
    field: str
    reference: str


@dataclass(frozen=True, slots=True)
class ServiceReview:
    scope_sha256: str
    opportunity_ref: str
    scenario: ServiceScenario
    bindings: tuple[ServiceReference, ...]
    referenced_fields: tuple[str, ...]
    unknown_fields: tuple[str, ...]
    missing_fields: tuple[str, ...]
    reasons: tuple[str, ...]
    independently_verified: bool = field(default=False, init=False)
    execution_authority: bool = field(default=False, init=False)


def _scope(raw, opportunity_ref, halted):
    decision = decide(Action.EVALUATE, halted=halted)
    if not decision.allowed:
        raise PermissionError(decision.reason)
    parse_reference(opportunity_ref)
    scenario = evaluate_service_scenario(raw)
    inputs = {name: getattr(scenario, name) for name in _ASSUMPTIONS}
    payload = dict(version=1, source_id=scenario.source_id,
                   opportunity_ref=opportunity_ref, assumptions=inputs)
    pin = hashlib.sha256(json.dumps(payload, sort_keys=True,
        separators=(',', ':'), ensure_ascii=True).encode('ascii')).hexdigest()
    return scenario, pin


def _validate_field(scenario, name):
    if type(name) is not str or name not in REVIEW_FIELDS:
        raise ValueError('invalid review field')
    if name in _ASSUMPTIONS and getattr(scenario, name) is None:
        raise ValueError('unknown assumption cannot have a value-bound reference')


def bind_reference(raw, *, opportunity_ref, field, reference, halted=None):
    """Associate an owner-declared reference with one exact scenario and field.

    No file is opened and neither the artifact nor its assertion is verified.
    The opportunity reference is likewise only a declared byte-identity pin.
    """
    scenario, pin = _scope(raw, opportunity_ref, halted)
    _validate_field(scenario, field)
    parse_reference(reference)
    return ServiceReference(pin, field, reference)


def inspect_review(raw, *, opportunity_ref, bindings, halted=None):
    """Prepare deterministic reasons for a non-privileged Council review.

    Halt state must come from a trusted caller. References are untrusted
    declarations, not a permission, proof of demand, or independent approval.
    No persistence, source reads, attempt consumption or external action.
    """
    scenario, pin = _scope(raw, opportunity_ref, halted)
    if type(bindings) not in (tuple, list) or len(bindings) > len(REVIEW_FIELDS) * MAX_PER_FIELD:
        raise ValueError('invalid reference collection')
    grouped = {name: set() for name in REVIEW_FIELDS}
    for item in bindings:
        if type(item) is not ServiceReference or type(item.scope_sha256) is not str or item.scope_sha256 != pin:
            raise ValueError('reference scope mismatch')
        _validate_field(scenario, item.field)
        parse_reference(item.reference)
        refs = grouped[item.field]
        if item.reference in refs or len(refs) >= MAX_PER_FIELD:
            raise ValueError('duplicate reference or field capacity exceeded')
        refs.add(item.reference)
    unknown = tuple(name for name in _ASSUMPTIONS if getattr(scenario, name) is None)
    referenced = tuple(name for name in REVIEW_FIELDS if grouped[name])
    missing = tuple(name for name in REVIEW_FIELDS if name not in unknown and not grouped[name])
    ordered = tuple(ServiceReference(pin, name, ref) for name in REVIEW_FIELDS
                    for ref in sorted(grouped[name]))
    reasons = (tuple('ASSUMPTION_UNKNOWN:' + name for name in unknown)
               + tuple('REFERENCE_REQUIRED:' + name for name in missing)
               + ('FINANCIAL:' + scenario.economic_status, 'CASH:' + scenario.cash_status,
                  'INDEPENDENT_REVIEW_REQUIRED'))
    return ServiceReview(pin, opportunity_ref, scenario, ordered, referenced, unknown, missing, reasons)


def verify_review_attachment(raw, *, opportunity_ref, bindings, field, reference,
                             path, halted=None, halt_check=None):
    """Compare one explicitly owner-selected local file to its exact review pin.

    Trusted caller supplies the selection and halt state, never source text or
    an agent. Compare the review before and after I/O; do not retain the path,
    bytes or verdict. A byte match is not independent factual verification,
    proof of a current opportunity, or permission to act.
    """
    _permit(halted, halt_check)
    before = inspect_review(raw, opportunity_ref=opportunity_ref,
                            bindings=bindings, halted=halted)
    parse_reference(reference)
    if type(field) is not str:
        raise ValueError('invalid attachment field')
    if field == 'opportunity':
        selected = reference == before.opportunity_ref
    else:
        selected = any(item.field == field and item.reference == reference
                       for item in before.bindings)
    if not selected:
        raise ValueError('attachment outside exact review scope')
    result = verify_reference(path, reference, halted=halted, halt_check=halt_check)
    _permit(halted, halt_check)
    after = inspect_review(raw, opportunity_ref=opportunity_ref,
                           bindings=bindings, halted=halted)
    if before != after:
        raise ValueError('review changed during byte comparison')
    return dict(result, scope_sha256=before.scope_sha256, field=field,
                opportunity_ref=before.opportunity_ref)
