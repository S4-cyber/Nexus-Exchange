"""Validate an offline review against the caller's independently computed checklist."""

NO_PICK = frozenset({
    "abstained", "invalid_reply", "blocked", "busy", "low_memory", "timeout",
    "unavailable", "verification_or_engine_error",
})
FIELDS = frozenset({"model", "execution_authorized", "tasks", "status", "highlight"})


class InvalidReview(ValueError):
    """The worker reply cannot be attributed to the current request."""


def verified_review(card, *, model, tasks):
    """Return only trusted tasks and a checked label. Never deliver the worker's mapping."""
    if (type(card) is not dict or card.keys() != FIELDS
            or type(card["model"]) is not str or card["model"] != model
            or card["execution_authorized"] is not False
            or type(card["tasks"]) is not list or not tasks
            or len(card["tasks"]) != len(tasks)):
        raise InvalidReview("Review scope changed")

    labels = []
    for row, expected in zip(card["tasks"], tasks, strict=True):
        if (type(row) is not dict or row.keys() != {"task", "instruction", "reasons"}
                or type(row["task"]) is not str or type(row["instruction"]) is not str
                or type(row["reasons"]) is not list
                or len(row["reasons"]) != len(expected["reasons"])
                or any(type(reason) is not str for reason in row["reasons"])
                or row != expected or not row["task"].strip() or not row["instruction"].strip()
                or row["task"] in labels):
            raise InvalidReview("Checklist changed")
        labels.append(expected["task"])

    choice, status = card["highlight"], card["status"]
    if type(status) is not str:
        raise InvalidReview("Invalid review status")
    if choice is None:
        if status not in NO_PICK:
            raise InvalidReview("Invalid review status")
    elif (type(choice) is not str or choice not in labels
          or status != ("agrees" if choice == labels[0] else "disagrees")):
        raise InvalidReview("Invalid review highlight")
    return {"model": model, "tasks": tasks, "status": status, "highlight": choice,
            "execution_authorized": False}
