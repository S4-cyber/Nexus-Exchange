"""Print a Scout review checklist from a JSON list of hold codes on stdin. Optional offline second opinion."""

import argparse
import hashlib
import json
import sys
import time

from nexus_exchange.governor import Action, decide
from nexus_exchange.model_pack import inspect_pack
from nexus_exchange.research_queue import KNOWN, research_queue
from tools import gguf_runtime as rt
from tools import reasoning_eval as bench


def example():
    return ["EXACT_DEADLINE_TIMEZONE_UNVERIFIED", "CASH_EXPOSURE_UNKNOWN"]


def plan(data):
    tasks = research_queue(data)
    return tasks, bool(data) and set(data) <= KNOWN


def inspect_weights(directory, spec, halted):
    manifest = {
        "schema": 1,
        "capability": "reasoning",
        "backend": "llama_cpp",
        "revision": spec.revision,
        "files": [{"name": spec.filename, "size": spec.size, "sha256": spec.digest}],
    }
    raw = json.dumps(manifest, sort_keys=True).encode()
    inspect_pack(
        directory,
        raw,
        expected_sha256=hashlib.sha256(raw).hexdigest(),
        approved=True,
        byte_budget=spec.size,
        halt_check=halted,
        timeout_seconds=90,
    )


def permitted(approved, halt_check):
    try:
        return (
            approved is True and decide(Action.RESEARCH_LOCAL, halted=rt.halt_state(halt_check)).allowed
        )
    except PermissionError:
        return False


def review(data, *, model=None, store=None, approved=False, halt_check=None):
    """Never replace, filter or reorder a deterministic task."""
    tasks, eligible = plan(data)
    result = {
        "tasks": tasks,
        "execution_authorized": False,
        "model": model,
        "highlight": None,
        "status": "rules_only",
    }
    if model is None:
        return result
    result["status"] = "blocked"
    if not eligible or not permitted(approved, halt_check) or model not in rt.MODELS or not store:
        return result
    reasons = {reason for row in tasks for reason in row["reasons"]}
    options = {name: instruction for name, instruction, _ in bench.RULES}
    known = {code for _, _, codes in bench.RULES for code in codes.split()}
    labels = sorted({row["task"] for row in tasks})
    if not reasons or reasons - known or set(labels) - options.keys():
        return result
    # Only allowlisted codes survive projection. No identifiers, prose or numbers from the owner.
    text = (
        "Pick the most important check for these unresolved holds. Return just its label. "
        "If uncertain return ABSTAIN.\n"
        + "\n".join(name + " = " + options[name] for name in labels)
        + "\nHolds: "
        + ", ".join(sorted(reasons))
    )
    try:
        guess = rt.classify(
            store,
            model,
            text,
            ["ABSTAIN", *labels],
            approved=approved,
            halt_check=halt_check,
            inspect_weights=inspect_weights,
        )
    except (BlockingIOError, FileExistsError):
        result["status"] = "busy"
    except PermissionError:
        result["status"] = "blocked"
    except MemoryError:
        result["status"] = "low_memory"
    except TimeoutError:
        result["status"] = "timeout"
    except OSError:
        result["status"] = "unavailable"
    except (ValueError, RuntimeError):
        result["status"] = "verification_or_engine_error"
    else:
        if permitted(approved, halt_check):
            if guess in labels:
                result["highlight"] = guess
                result["status"] = "agrees" if guess == tasks[0]["task"] else "disagrees"
            else:
                result["status"] = "abstained" if guess == "ABSTAIN" else "invalid_reply"
    return result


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


def markdown(card):
    """Only print trusted task text. Never interpolate owner input or worker prose."""
    lines = [
        "# Nexus Exchange · Scout document checklist",
        "",
        "Work through the checks in order. No action is authorized.",
        "",
    ]
    for task in card["tasks"]:
        lines.append(f"- [ ] **{task['task']}** — {task['instruction']}")
    if card["model"]:
        lines.extend(["", "## Local second opinion", ""])
        if card["highlight"]:
            lines.append(
                f"The model {card['status']} with the first check. It highlighted `{card['highlight']}`."
            )
        else:
            lines.append(f"No item highlighted. Review status was `{card['status']}`.")
        lines.append("The rules determine the order. All holds still apply.")
    return "\n".join(lines)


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
