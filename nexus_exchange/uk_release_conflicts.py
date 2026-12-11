"""Conservative status conflicts in validated, retained UK release observations.

A notice reappearing as active does not erase contrary evidence for that same
provider, notice and process. This is a review hold, not a cancellation finding.
"""

_ADVERSE = frozenset({"ACTIVE_STATUS_UNCONFIRMED", "NOT_SUPPORTED_TENDER_EVENT",
                      "AWARD_OR_CONTRACT_EVENT_PRESENT"})


def _identity(row):
    if row["source"] not in ("uk_tender", "uk_contracts"):
        return None
    return row["source"], row["key"], row["ocid"]


def adverse_identity(row):
    """Identify retained contrary status/event evidence; ignore search limits."""
    identity = _identity(row)
    if identity is not None and _ADVERSE.intersection(row["blockers"]):
        return identity
    return None


def status_conflict(row, adverse):
    """Only flag apparent research candidates; existing holds remain intact."""
    identity = _identity(row)
    return (identity is not None and row["research_candidate_at_collection"] is True
            and identity in adverse)


class ProcessIdentityReview:
    """Track contradictory process assignments in one bounded archive scan."""

    def __init__(self):
        self._first = {}
        self._conflicts = set()

    def observe(self, row):
        identity = _identity(row)
        if identity is not None:
            source, key, ocid = identity
            scope = (source, key)
            if self._first.setdefault(scope, ocid) != ocid:
                self._conflicts.add(scope)

    def conflicts(self, row):
        identity = _identity(row)
        return identity is not None and identity[:2] in self._conflicts
