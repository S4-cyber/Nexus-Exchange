"""Single owner-thread review ticket. Workers see a detached list of Scout holds."""
import sqlite3
from contextlib import contextmanager
from functools import partial
from threading import Event

from . import gguf_runtime as runtime
from . import local_review
from .checklist_store import STATES, context_for
from .cycle_history import latest
from .cycle_journal import shortlist_digest
from .discovery_history import receipt_snapshot
from .event_store import read_projection
from .lead_store import LeadStore, ResultChangedError
from .owner_profile import ProfileStore
from .research_queue import KNOWN, next_check, research_queue
from .review_contract import verified_review


@contextmanager
def _notice_stores(directory, halted):
    """Read the committed selection on the UI thread without creating missing stores."""
    if halted is not False:
        raise PermissionError("Review blocked")
    directory = directory.absolute()
    archive_path = directory / "scout-leads.sqlite3"
    if not archive_path.exists():
        raise ResultChangedError("No saved search results.")
    profile_path = directory / "owner-profile.sqlite3"
    try:
        profile_path.lstat()
    except FileNotFoundError:
        profile = None  # Preferences are optional on first use.
    else:
        with ProfileStore.open_read_only(profile_path) as profiles:
            profile = profiles.load(halted=halted)
    with LeadStore.open_read_only(archive_path) as archive:
        yield archive, profile


def resolve_selected_notice(directory, report, index, *, now, halted):
    with _notice_stores(directory, halted) as (archive, profile):
        return archive.resolve_result(report, index, now=now, profile=profile, halted=halted)


def resolve_notice_details(directory, source, notice, *, now, halted, expected_digest=None):
    with _notice_stores(directory, halted) as (archive, profile):
        return archive.resolve_notice(source, notice, now=now, profile=profile,
                                      expected_observation_sha256=expected_digest, halted=halted)


def resolve_receipt_notice(directory, report, index, *, now, halted):
    """Recheck the receipt and project today's holds from one read-only snapshot."""
    if (type(report) is not dict or report.get("format") != "nexus-scout-receipt-review-v1"
            or type(report.get("observations")) is not list or type(index) is not int
            or not 0 <= index < len(report["observations"])):
        raise ValueError("Select a numbered receipt observation.")
    selected = report["observations"][index]
    with _notice_stores(directory, halted) as (archive, profile):
        with receipt_snapshot(archive.db, report.get("task_id"), report.get("receipt_sha256"),
                              now=now, halted=halted) as fresh:
            observations = fresh["observations"]
            if type(selected) is not dict or len(observations) != len(report["observations"]):
                raise ResultChangedError("Receipt observations changed.")
            current = observations[index]
            # Age and deadline holds can change while the receipt remains open.
            if (current["latest_state"] != "SAME_OBSERVATION" or
                    any(selected.get(k) != v for k, v in current.items() if k != "blockers")):
                raise ResultChangedError("Select the current edition from Scout history.")
            lead = archive.resolve_notice(current["source"], current["notice_id"], now=now,
                profile=profile, expected_observation_sha256=current["observation_sha256"], halted=halted)
            if any(lead[k] != current[k] for k in ("key", "retrieved_at", "title", "source_url")):
                raise ResultChangedError("Observation changed.")
            return lead


def resolve_brief_notice(directory, history, index, *, digest, pinned, now, halted):
    """Reopen only the displayed edition. Recompute current holds and preferences."""
    if halted is not False:
        raise PermissionError("Review blocked")
    brief = latest(directory) if pinned is None else history.read(pinned)
    if brief is None or type(digest) is not str or (
            shortlist_digest(brief, read_projection(history.db)["history"]) != digest):
        raise ResultChangedError("The selected brief changed.")
    rows = brief["shortlist"]
    if type(index) is not int or not 0 <= index < len(rows):
        raise ValueError("Select one shortlisted notice.")
    row = rows[index]
    lead = resolve_notice_details(directory, row["source"], row["notice_id"], now=now,
                                  expected_digest=row["observation_sha256"], halted=halted)
    if (lead["key"] != row["lead_key"] or lead["retrieved_at"] != row["retrieved_at"]
            or lead["title"] != row["title"] or lead["source_url"] != row["url"]):
        raise ResultChangedError("The selected observation changed.")
    return lead


def resolve_saved_notice(directory, initial, *, now, halted):
    """A missing or changed archive must never be initialized by opening a checklist."""
    with _notice_stores(directory, halted) as (archive, profile):
        rows = archive.browse(now=now, source=initial["source"], lead_key=initial["lead_key"],
                              profile=profile, limit=1, halted=halted)["leads"]
        if not rows or context_for(rows[0]) != initial:
            raise ResultChangedError("Observation or profile changed. Refresh Scout history.")
        return rows[0]


def review_snapshot(lead):
    """Keep transient holds separate from the persistent owner notes key."""
    return context_for(lead), tuple(lead["blockers"])


def require_review_snapshot(lead, expected):
    """A new release may affect an old one even if its observation digest is unchanged."""
    if review_snapshot(lead) != expected:
        raise ResultChangedError("Notice, holds or profile changed. Reopen the checklist.")
    return True


_HOLD_LABELS = {
    "LATER_UK_EVENT_IN_ARCHIVE": "Later UK release on file",
    "AMBIGUOUS_UK_EVENT_IN_ARCHIVE": "Multiple latest UK releases",
    "UK_PROCESS_IDENTITY_CONFLICT_IN_ARCHIVE": "Conflicting UK process IDs",
    "UK_RELEASE_STATUS_CONFLICT_IN_ARCHIVE": "Conflicting UK statuses",
    "REPORTED_DEADLINE_PASSED": "Reported deadline passed",
    "REPORTED_DEADLINE_DATE_PASSED_OR_TODAY": "Deadline today or earlier",
    "OBSERVATION_STALE": "Observation stale",
    "OBSERVATION_IN_FUTURE": "Observation dated in the future",
}


def qualification_progress(lead, saved):
    """Combine a validated checklist and current holds without exposing owner notes."""
    context, holds = review_snapshot(lead)
    flags = ("execution_eligible", "external_authority", "independent_verification_complete")
    tasks = saved.get("tasks")
    if (saved.get("context") != context or any(saved.get(flag) is not False for flag in flags)
            or type(tasks) is not list or len(tasks) != len(lead["todo"])
            or type(saved.get("total")) is not int or saved["total"] != len(tasks)):
        raise ValueError("Checklist does not match this notice.")
    groups: dict[str, list] = {state: [] for state in STATES}
    for task, required in zip(tasks, lead["todo"]):
        if (type(task) is not dict or task.get("independently_verified") is not False
                or type(task.get("state")) is not str or task["state"] not in groups
                or any(task.get(k) != required[k] for k in ("key", "instruction"))):
            raise ValueError("Invalid qualification check.")
        groups[task["state"]].append(required["key"])
    counts = {key: len(items) for key, items in groups.items()}
    if type(saved.get("evidence_noted")) is not int or saved["evidence_noted"] != counts["evidence_noted"]:
        raise ValueError("Inconsistent checklist totals.")
    outstanding = groups["needs_followup"] or groups["pending"]
    lines = [f"{counts['pending']} pending   ·   {counts['needs_followup']} follow-up   ·   "
             f"{counts['evidence_noted']} of {len(tasks)} noted   ·   Independent verification pending",
             f"{len(holds)} holds   ·   {next_check(holds)}"]
    alerts = [label for code, label in _HOLD_LABELS.items() if code in holds]
    if alerts:
        lines.append(" • ".join(alerts))
    return dict(next_key=outstanding[0] if outstanding else None, text="\n".join(lines),
                hold_count=len(holds), **counts, **dict.fromkeys(flags, False))


class ReviewJob:
    def __init__(self, executor, halted):
        self.executor = executor
        self.halted = halted
        self.future = None
        self.cancelled = Event()
        self.model = None
        self.holds: tuple[str, ...] = ()

    def pending(self):
        return self.future is not None

    def cancel(self):
        self.cancelled.set()

    def start(self, model, holds):
        if self.pending() or self.halted() is not False:
            raise PermissionError("Review blocked")
        research_queue(holds)
        if model not in runtime.MODELS or not holds or set(holds) - KNOWN:
            raise ValueError("Unrecognized model or hold")
        self.model = model
        self.holds = tuple(holds)
        self.cancelled = Event()
        self.future = self.executor.submit(
            local_review.review, self.holds, model=model, store=runtime.bundled_store(),
            approved=True, halt_check=self.stopped,
        )

    def stopped(self):
        return self.cancelled.is_set() or self.halted() is not False

    def collect(self, current):
        if self.future is None or not self.future.done():
            raise RuntimeError("Review is not ready")
        future, self.future = self.future, None
        result = future.result()
        if self.stopped() or self.holds != tuple(current):
            return None
        return verified_review(result, model=self.model, tasks=research_queue(current))


def describe(result):
    tasks = result["tasks"]
    chosen = next((item for item in tasks if item["task"] == result["highlight"]), None)
    if chosen is not None and result["status"] in {"agrees", "disagrees"}:
        if chosen == tasks[0]:
            return "Matches the first check. " + tasks[0]["instruction"]
        return "Different suggestion. " + chosen["instruction"] + " Keep the original order."
    return {
        "abstained": "No suggestion. Follow the existing checklist.",
        "low_memory": "Insufficient free memory. Follow the existing checklist.",
        "busy": "Another local review is running. Follow the existing checklist.",
        "blocked": "Review stopped. All holds remain in place.",
        "timeout": "Review timed out. All holds remain in place.",
        "unavailable": "Model unavailable. Keep the included Nexus-models folder with the apps.",
    }.get(result["status"], "Review failed verification. Follow the existing checklist.")


class ReviewStrip:
    """Root polls through page destruction. Never deliver to a different notice."""

    def __init__(self, root, parent, job, busy, snapshot, *, example=False):
        from tkinter import ttk

        self.root = root
        self.job = job
        self.busy = busy
        self.snapshot = snapshot
        self.own = False
        title = "Local AI  /  Experimental second opinion"
        if example:
            title += "  /  Fictional example"
        self.frame = ttk.LabelFrame(parent, text=title, padding=6)
        buttons = ttk.Frame(self.frame)
        buttons.pack(anchor="w")
        self.ask = []
        for model, title in (("gemma", "Ask Gemma 4"), ("deepseek", "Ask DeepSeek")):
            button = ttk.Button(buttons, text=title, command=partial(self.start, model))
            button.pack(side="left", padx=(0, 5))
            self.ask.append(button)
        self.stop = ttk.Button(buttons, text="Stop review", state="disabled", command=self.clear)
        self.stop.pack(side="left")
        hint = ("Verify the closing time before checking costs. " if example else "")
        self.hint = hint + "One offline check per click. The model cannot clear a hold."
        self.label = ttk.Label(self.frame, text=self.hint, wraplength=570 if example else 730, justify="left")
        self.label.pack(fill="x", pady=(4, 0))
        self.frame.bind("<Destroy>", self.destroyed, add="+")
        self.refresh()

    def refresh(self, text=None):
        """Only show an answer and enable review when the Governor allows it."""
        if not self.frame.winfo_exists():
            return
        halted = self.job.halted() is not False
        for button in self.ask:
            button.configure(state="disabled" if halted or self.own else "normal")
        self.stop.configure(state="normal" if self.own else "disabled")
        if halted:
            text = "Halted. Check the stop before choosing Settings → Resume offline."
        self.label.configure(text=text or self.hint)

    def destroyed(self, event):
        if event.widget == self.frame and self.own:
            self.job.cancel()

    def clear(self):
        if self.own:
            self.job.cancel()
        self.refresh("Stopping review…" if self.own else None)

    def start(self, model):
        if self.busy() or self.own:
            self.label.configure(text="Wait for the current task to finish.")
            return
        if self.job.halted() is not False:
            self.refresh()
            return
        try:
            identity, holds = self.snapshot()
            self.job.start(model, holds)
        except (ValueError, TypeError, KeyError, RuntimeError, OSError, sqlite3.Error):
            self.label.configure(text="No current reviewable checks. Refresh the notice or use the checklist.")
            return
        self.own = True
        name = "Gemma 4" if model == "gemma" else "DeepSeek"
        self.refresh(name + " is checking the hold codes on this computer…")
        self.root.after(100, self.poll, identity, name)

    def poll(self, identity, name):
        from tkinter import TclError

        if not self.job.future.done():
            self.root.after(100, self.poll, identity, name)
            return
        current = ()
        try:
            if self.frame.winfo_exists() and not self.job.stopped():
                key, holds = self.snapshot()
                if key == identity:
                    current = tuple(holds)
        except (OSError, KeyError, TypeError, ValueError, RuntimeError, TclError, sqlite3.Error):
            self.job.cancel()
        try:
            result = self.job.collect(current)
            text = (name + " · " + describe(result) if result is not None
                    else "Review discarded. All holds remain in place.")
        except (OSError, ValueError, RuntimeError, TypeError, KeyError, MemoryError):
            text = "Review unavailable. Keep all original checks."
        self.own = False
        self.refresh(text)
