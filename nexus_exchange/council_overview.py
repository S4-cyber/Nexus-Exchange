"""Compact presentation of an already validated local Council snapshot.

No authority, persistence, scoring, callback or new runtime operation.
"""

_STATES = ("LOCAL_CHECK_FITS", "LOCAL_CHECK_FAILS", "UNRESOLVED")
_HOLDS = (None, "SOURCE_REVIEW_REQUIRED", "CONTRACTOR_INTELLIGENCE_ONLY", "SOURCE_NOT_SELECTED")


def overview_values(snapshot):
    """Summarize fixed local fields; this does not replace snapshot validation."""
    try:
        criteria = snapshot["criteria"]
        if type(criteria) is not list or len(criteria) != 5:
            raise ValueError("five Council checks required")
        states = [row["state"] for row in criteria]
        if any(type(state) is not str or state not in _STATES for state in states):
            raise ValueError("unknown local check state")
        referenced, total, unknown, verified = (snapshot[key] for key in
            ("referenced", "total", "unknown", "independently_verified_count"))
        if (any(type(value) is not int for value in (referenced, total, unknown, verified))
                or not 0 <= referenced <= total or not 0 <= unknown <= total - referenced
                or total <= 0 or verified != 0):
            raise ValueError("invalid local coverage")
        hold = snapshot["source_hold"]
        if hold not in _HOLDS:
            raise ValueError("unknown source hold")
        fit, fail, unresolved = (states.count(state) for state in _STATES)
        return (f"{fit} fit / {fail} fail / {unresolved} unresolved",
                f"{referenced}/{total} noted; {unknown} unknown", "0 independently verified",
                hold if hold is not None else "No local source hold; not clearance")
    except (KeyError, TypeError) as exc:
        raise ValueError("invalid Council overview fields") from exc


class CouncilOverview:
    """Read-only native cards; discard prior values before each refresh."""
    def __init__(self, parent, *, before):
        from tkinter import ttk
        self.before = before
        self.frame = ttk.Frame(parent)
        self.values = []
        for i, heading in enumerate(("Local model checks", "Assumption references",
                                     "Factual verification", "Source hold")):
            card = ttk.LabelFrame(self.frame, text=heading, padding=(8, 4))
            card.grid(row=i // 2, column=i % 2, sticky="nsew", padx=3, pady=2)
            label = ttk.Label(card, text="", anchor="w", wraplength=300, justify="left")
            label.pack(fill="x")
            self.values.append(label)
        for i in range(2):
            self.frame.columnconfigure(i, weight=1, uniform="council-overview")

    def clear(self):
        self.frame.pack_forget()
        for label in self.values:
            label.configure(text="")

    def display(self, snapshot):
        self.clear()
        values = overview_values(snapshot)
        for label, value in zip(self.values, values):
            label.configure(text=value)
        self.frame.pack(before=self.before, fill="x", padx=8, pady=(2, 0))
