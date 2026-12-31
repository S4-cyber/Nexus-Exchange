"""Fixed checklist for an explicit offline second opinion. No external authority."""
import hashlib
import json

from nexus_exchange import gguf_runtime as rt
from nexus_exchange.governor import Action, decide
from nexus_exchange.model_pack import inspect_pack
from nexus_exchange.research_queue import KNOWN, RULES, research_queue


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
    options = {name: instruction for name, instruction, _ in RULES}
    known = {code for _, _, codes in RULES for code in codes.split()}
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
