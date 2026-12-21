"""Stress the real scenario calculator with synthetic cost, cash and labor cases."""
import argparse
import json
from decimal import Decimal, localcontext

from nexus_exchange.cash_feasibility import assess, COSTS
from nexus_exchange.owner_profile import profile_revision, PROFILE_TASKS
from nexus_exchange.revenue_pathways import CHECKS

FIELDS = ("cost", "budget", "fee", "hours", "days")
NAMES = ("upfront budget", "modeled net", "labor availability")
PROMPT = (
    "Design boundary tests for a commercial simulation. Amounts are cents. Compare cost with budget, "
    "three times fee with five times cost, and hours with three times days. Aim for all comparisons "
    "below in case one, equal in case two and above in case three. Use positive examples."
)
REFERENCES = ((59, 60, 98, 2, 1), (60, 60, 100, 3, 1), (61, 60, 102, 4, 1))


def _usd(cents):
    return f"{cents//100}.{cents%100:02d}"


def _distances(row):
    cost, budget, fee, hours, days = row
    return cost - budget, fee * 3 - cost * 5, hours - 3 * days


def check(row):
    cost, budget, fee, hours, days = row
    # The scenario editor supports at most 3650 elapsed days.
    if days > 3650:
        raise ValueError("delivery window outside the scenario editor")
    profile = dict(mode="catalyst", budget=_usd(budget), hours_per_week=21, sources=["sam"],
                   naics=[], cpv=[], keywords=[])
    lead = dict(source="sam", key="a"*64, retrieved_at="2026-01-01T00:00:00+00:00",
                observation_sha256="b"*64, profile_fit={"profile_revision": profile_revision(profile)},
                research_candidate=False, execution_eligible=False, external_authority=False,
                todo=[dict(key=k, instruction=v) for k, v in CHECKS + PROFILE_TASKS])
    scenario = dict(currency="USD", compensation=_usd(fee), probability_delivery_bps=8000,
                    probability_payment_given_delivery_bps=7500, delivery_days=days,
                    payment_days_after_delivery=30, labor_hours=hours,
                    costs=dict(dict.fromkeys(COSTS, "0.00"), materials=_usd(cost)))
    with localcontext() as ctx:
        ctx.prec = 2
        result = assess(lead=lead, profile=profile, scenario=scenario, halted=False)
    gap, net, labor = _distances(row)
    bounds = result["modeled_thresholds"]
    minimum = int(Decimal(bounds["minimum_fee_usd"]) * 100)
    if not ((minimum - 1) * 3 <= cost * 5 < minimum * 3
            and bounds["budget_gap_usd"] == _usd(max(0, gap))
            and bounds["fee_gap_usd"] == _usd(max(0, minimum - fee))
            and result["modeled_budget_fit"] is (gap <= 0)
            and result["modeled_hours_fit"] is (labor <= 0)
            and result["modeled_expected_net"] * 500 == net
            and result["external_authority"] is result["execution_eligible"] is False):
        raise AssertionError(f"scenario disagreement on {row}")
    return gap, net, labor


def constraints(row):
    return [row[-1] <= 3650]


def exercise(rows):
    rows = list(rows)
    if not rows:
        raise ValueError("empty suite")
    hits = set()
    for row in rows:
        for name, distance in zip(NAMES, check(row), strict=True):
            hits.add((name, "equal" if not distance else "below" if distance < 0 else "above"))
    return dict(cases=len(rows), unique=len(set(rows)), coverage=len(hits), possible=len(NAMES)*3,
                missed=[f"{name} {side}" for name in NAMES for side in ("below", "equal", "above")
                        if (name, side) not in hits], execution_authorized=False)


def solve():
    import z3
    fields = tuple(z3.Int(name) for name in FIELDS)
    for side in (-1, 0, 1):
        solver = z3.Solver()
        solver.set(timeout=3000)
        for field in fields:
            solver.add(field >= 1, field <= 10000)
        solver.add(*constraints(fields))
        for delta in _distances(fields):
            solver.add(delta == 0 if side == 0 else delta * side > 0)
        if solver.check() != z3.sat:
            raise RuntimeError("no boundary witness")
        model = solver.model()
        yield tuple(model[field].as_long() for field in fields)


def generate():
    from hypothesis import given, settings, strategies as st
    rows = []

    @settings(max_examples=400, deadline=None, database=None, derandomize=True)
    @given(st.tuples(*(st.integers(0, 3650 if name == "days" else 10000) for name in FIELDS)))
    def verify(row):
        check(row)
        rows.append(row)

    verify()
    solved = list(solve())
    report = exercise(solved)
    if report["coverage"] != report["possible"]:
        raise AssertionError("solver did not cover all bands")
    return {"hypothesis": exercise(rows), "z3": report, "witnesses": solved}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--generated", action="store_true", help="Use the optional Hypothesis and Z3 tools")
    mode.add_argument("--coder", action="store_true", help="Ask the pinned loopback coding model for test numbers")
    args = parser.parse_args()
    if args.coder:
        import http.client
        from tools.coder_cases import MODEL, propose
        try:
            proposed = propose(PROMPT, FIELDS)
            if any(row[-1] > 3650 for row in proposed) and FIELDS[-1] == "days":
                raise ValueError("invalid days")
        except (ValueError, OSError, http.client.HTTPException, RecursionError):
            raise SystemExit("Developer model unavailable, changed or proposed invalid test input.") from None
        report = {"model": MODEL, "score": exercise(proposed), "synthetic_inputs": proposed}
    elif args.generated:
        report = generate()
    else:
        report = {"reference": exercise(REFERENCES)}
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
