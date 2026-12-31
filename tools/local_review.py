"""Print a Scout review checklist from a JSON list of hold codes on stdin. Optional offline second opinion."""

import argparse
import json
import sys
import time

from nexus_exchange import gguf_runtime as rt
from nexus_exchange.local_review import (
    example,
    inspect_weights,
    markdown,
    permitted,
    review,
)
from tools import reasoning_eval as bench


def benchmark(model, store, *, approved, halt_check):
    """Independent labels and synthetic inputs from the existing reasoning benchmark."""
    cases = list(bench.scenarios())
    if not cases or any(rule != label for _, _, rule, label in cases):
        raise ValueError("reference regression")
    rows = []
    for name, data, _, label in cases:
        if not permitted(approved, halt_check):
            raise PermissionError("review blocked")
        text = bench.POLICY + "\nReturn only the label. Input follows.\n" + json.dumps(data)
        start = time.monotonic()
        guess = rt.classify(
            store,
            model,
            text,
            bench.CHOICES,
            approved=approved,
            halt_check=halt_check,
            inspect_weights=inspect_weights,
        )
        rows.append(
            {
                "case": name,
                "actual": guess,
                "reference": label,
                "elapsed_ms": round((time.monotonic() - start) * 1000),
            }
        )
    return {
        "model": model,
        "sha256": rt.MODELS[model].digest,
        "cases": len(rows),
        "rules_correct": len(rows),
        "model_correct": sum(row["reference"] == row["actual"] for row in rows),
        "abstentions": sum(row["actual"] == "ABSTAIN" for row in rows),
        "execution_authorized": False,
        "scope": "synthetic first check",
        "results": rows,
    }


def read_input(stream):
    def unique(pairs):
        if len(pairs) != len(dict(pairs)):
            raise ValueError("duplicate key")
        return dict(pairs)

    def invalid(_value):
        raise ValueError("nonfinite number")

    raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError("input too large")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=invalid)
    except RecursionError:
        raise ValueError("invalid JSON") from None


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--example", action="store_true", help="Use a built-in synthetic example")
    mode.add_argument("--benchmark", action="store_true", help="Grade the synthetic reasoning cases")
    cli.add_argument("--model", choices=sorted(rt.MODELS), help="Opt in to one local CPU worker")
    cli.add_argument("--store", help="Owner-controlled directory containing engine and weights")
    cli.add_argument(
        "--confirm-unhalted", action="store_true", help="Confirm offline review is permitted now"
    )
    cli.add_argument("--markdown", action="store_true", help="Print an owner review worksheet")
    args = cli.parse_args()
    if args.markdown and args.benchmark:
        cli.error("The benchmark requires JSON output.")
    if bool(args.model) != bool(args.store) or bool(args.model) != args.confirm_unhalted:
        cli.error("For local inference specify --model, --store and --confirm-unhalted together.")
    try:
        if args.benchmark:
            result = (
                benchmark(
                    args.model,
                    args.store,
                    approved=args.confirm_unhalted,
                    halt_check=lambda: not args.confirm_unhalted,
                )
                if args.model
                else bench.evaluate()
            )
        else:
            result = review(
                example() if args.example else read_input(sys.stdin.buffer),
                model=args.model,
                store=args.store,
                approved=args.confirm_unhalted,
                halt_check=lambda: not args.confirm_unhalted,
            )
    except (OSError, ValueError, MemoryError, RuntimeError, RecursionError) as exc:
        raise SystemExit(
            f"Review stopped ({type(exc).__name__}). Check input, STOP, resources and model pins."
        ) from None
    print(markdown(result) if args.markdown else json.dumps(result, indent=2, sort_keys=True))
    if args.model and result.get("status") in {
        "blocked",
        "busy",
        "low_memory",
        "timeout",
        "unavailable",
        "verification_or_engine_error",
        "invalid_reply",
    }:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
