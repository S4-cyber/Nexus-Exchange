"""In-window oversight for current activity and recent cycle results."""
import sqlite3
from datetime import datetime, timezone
from functools import partial
from tkinter import StringVar
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText
from .activity_panel import ActivityPanel
from .cycle_journal import comparison, describe_outcome, shortlist_digest
from .event_store import read_projection
from .engagement import brief_text
from .engagement_files import INBOX, OUTPUTS
from .scout_discovery import SOURCE_LABELS
from .scout_review import resolve_brief_notice


STATUS = {"produced": "Completed", "existing": "Already complete", "held": "Needs attention"}


class BriefNotices:
    """One explicit selection per displayed cycle, including archived cycles."""

    def __init__(self, parent, directory, history, blocked, open_notice):
        self.directory = directory
        self.history = history
        self.blocked = blocked
        self.open_notice = open_notice
        bar = ttk.Frame(parent)
        bar.pack(fill="x", pady=(4, 0))
        self.choice = ttk.Combobox(bar, state="disabled", width=14)
        self.choice.pack(side="left", fill="x", expand=True)
        self.button = ttk.Button(bar, text="Review notice", command=self.open, state="disabled")
        self.button.pack(side="left", padx=(5, 0))
        self.choice.bind("<<ComboboxSelected>>", self.selected)
        self.status = ttk.Label(parent, wraplength=430, justify="left")
        self.status.pack(fill="x", pady=3)
        self.digest = self.pinned = None
        self.labels = []

    def display(self, brief, pinned, events):
        self.digest = None
        self.pinned = pinned
        self.labels = []
        self.choice.set("")
        self.choice.configure(values=(), state="disabled")
        self.button.configure(state="disabled")
        self.status.configure(text="")
        if not brief or not brief["shortlist"]:
            return
        try:
            self.digest = shortlist_digest(brief, events)
        except (TypeError, ValueError, KeyError, OverflowError):
            self.status.configure(text="No verified shortlist link. Review saved leads in Research.")
            return
        for n, row in enumerate(brief["shortlist"], 1):
            match = "Returned" if row["observed_this_cycle"] else "Archive only"
            title = " ".join(row["title"].split())
            self.labels.append(f"{n}. {SOURCE_LABELS[row['source']]} · {match} · {title[:100]}")
        self.choice.configure(values=self.labels, state="readonly")
        self.choice.set("Choose a shortlisted notice")

    def selected(self, _event=None):
        # Tk 9 can return an empty string for current() before selection.
        ready = self.digest is not None and self.choice.get() in self.labels
        self.button.configure(state="normal" if ready else "disabled")
        self.status.configure(text="")

    def open(self):
        if self.blocked() is not False:
            self.status.configure(text="Check the halt or wait for active work to finish before reviewing.")
            return
        try:
            row = resolve_brief_notice(self.directory, self.history, self.labels.index(self.choice.get()),
                                       digest=self.digest, pinned=self.pinned,
                                       now=datetime.now(timezone.utc), halted=False)
            if self.blocked() is not False:
                raise PermissionError("Review blocked")
        except (ValueError, KeyError, TypeError, OSError, sqlite3.Error, OverflowError, RecursionError):
            self.status.configure(text="Brief or notice could not be verified. Check storage or refresh saved leads.")
            return
        self.status.configure(text="")
        self.open_notice(row)


class EngagementReports:
    notices = None

    def __init__(self, parent, open_folder, history, *, directory, blocked, open_notice):
        self.history = history
        self.latest = None
        self.latest_error = None
        self.pinned = None
        self.rendered_header = None
        self.labels = ["Latest cycle"]
        self.keys = [None]
        self.choice = StringVar(parent, value=self.labels[0])
        self.pickers = []
        self.tabs = ttk.Notebook(parent)
        self.tabs.pack(fill="both", expand=True)
        self.summary = ttk.Frame(self.tabs)
        files = ttk.Frame(self.tabs, padding=(5, 3))
        self.files = files
        self.live_page = ttk.Frame(self.tabs, padding=(4, 0))
        for page, name in ((self.live_page, "Activity"), (self.summary, "Cycle briefs"), (files, "Work files")):
            self.tabs.add(page, text=name)
        self.tabs.enable_traversal()
        self.activity = ActivityPanel(self.live_page)
        for page in (self.summary, files):
            bar = ttk.Frame(page)
            bar.pack(fill="x", pady=(0, 3))
            ttk.Label(bar, text="Cycle").pack(side="left", padx=(2, 6))
            picker = ttk.Combobox(bar, state="readonly", textvariable=self.choice, values=self.labels)
            picker.pack(side="left", fill="x", expand=True)
            picker.bind("<<ComboboxSelected>>", self.select_cycle)
            self.pickers.append(picker)
        self.actions = ttk.Frame(self.summary)
        self.actions.pack(fill="x")
        self.notices = BriefNotices(self.summary, directory, history, blocked, open_notice)
        self.text = ScrolledText(self.summary, wrap="word", width=1, height=4, padx=10, pady=8)
        self.text.pack(fill="both", expand=True)
        actions = ttk.Frame(files)
        actions.pack(fill="x")
        for name, label in ((INBOX, "Open inbox"), (OUTPUTS, "Open completed files")):
            ttk.Button(actions, text=label, command=partial(open_folder, name)).pack(side="left", padx=2)
        self.detail = ttk.Label(files, anchor="w", justify="left", wraplength=440)
        self.detail.pack(fill="x", pady=4)
        files.bind("<Configure>", lambda event: self.detail.configure(wraplength=max(180, event.width - 18)), add="+")
        table = ttk.Frame(files)
        table.pack(fill="both", expand=True)
        self.listing = ttk.Treeview(table, columns=("status",), selectmode="browse", height=3)
        self.listing.heading("#0", text="Input file")
        self.listing.column("#0", width=170, minwidth=80)
        self.listing.heading("status", text="Result")
        self.listing.column("status", width=125, minwidth=96, stretch=False)
        scrollbar = ttk.Scrollbar(table, orient="vertical", command=self.listing.yview)
        scrollbar.pack(side="right", fill="y")
        self.listing.configure(yscrollcommand=scrollbar.set)
        self.listing.pack(fill="both", expand=True)
        self.listing.bind("<<TreeviewSelect>>", self.selected)
        self.items = {}

    def selected(self, _event=None):
        selected = self.listing.selection()
        item = self.items.get(selected[0]) if selected else None
        if item:
            detail = item["reason"] if item["status"] == "held" else "Output: " + item["output"]
            self.detail.configure(text=item["name"] + " · " + item["operation"] + "\n" + detail)

    def update_cycles(self, latest, *, error=None):
        self.latest_error = error
        first_label = "Latest cycle"
        try:
            earlier = self.history.earlier(latest)
        except (sqlite3.Error, ValueError, OverflowError):
            earlier = []
            first_label += " (history unavailable)"
        self.latest = latest
        self.keys = [None] + [row[0] for row in earlier]
        labels = [first_label]
        occurrences: dict[str, int] = {}
        for _, stamp, status in earlier:
            label = stamp[:19].replace("T", " ") + " UTC · " + status if stamp else status
            count = occurrences.get(label, 0) + 1
            occurrences[label] = count
            labels.append(label if count == 1 else f"{label} ({count})")
        self.labels = labels
        for picker in self.pickers:
            picker.configure(values=labels)
        if self.pinned and self.pinned in self.keys:
            index = self.keys.index(self.pinned)
            self.choice.set(labels[index])
            # The selected digest is stable, but its predecessor and journal
            # can change or disappear independently during rotation.
            self.select_cycle(refresh=True)
            return
        self.show_latest()

    def show_latest(self):
        self.choice.set(self.labels[0])
        self.select_cycle()

    def select_cycle(self, _event=None, *, refresh=False):
        self.pinned = self.keys[self.labels.index(self.choice.get())]
        try:
            if self.pinned:
                self.display(self.history.read(self.pinned), refresh=refresh)
            else:
                self.display(self.latest, error=self.latest_error)
        except (ValueError, TypeError, KeyError, AttributeError, IndexError, OSError, sqlite3.Error, RecursionError, OverflowError):
            self.display(None, error="This cycle report could not be read. Choose another cycle.")

    def journal_status(self, brief):
        return describe_outcome(brief, lambda: read_projection(self.history.db)["history"])

    def report_header(self, brief, events):
        if events is None:
            return "Journal: unavailable — completion unconfirmed"
        status = describe_outcome(brief, lambda: events)
        index = self.keys.index(self.pinned)
        if index + 1 == len(self.keys):
            return status
        try:
            previous = self.history.read(self.keys[index + 1])
            detail = comparison(brief, previous, events)
        except (ValueError, sqlite3.Error, OSError, OverflowError):
            detail = "Comparison unavailable. The previous brief needs review."
        return status + "\n\n" + detail

    def display(self, brief, *, error=None, refresh=False):
        summary = error or "Choose Engage on Home to prepare your first brief."
        hint = error or "Completed files and anything needing attention will appear here after a cycle."
        rows = []
        header = None
        events = None
        if brief is not None:
            if not isinstance(brief, dict):
                raise ValueError("Invalid saved brief.")
            try:
                events = read_projection(self.history.db)["history"]
            except (ValueError, sqlite3.Error, OSError):
                pass
            header = self.report_header(brief, events)
            if refresh and self.rendered_header == header:
                return  # Keep the scroll position and file selection for an unchanged pinned digest.
            summary = header + "\n\nReport contents (not independently attested)\n" + brief_text(brief)
            jobs = brief["jobs"]
            if jobs.get("issue"):
                hint = jobs["issue"]
            elif jobs["full"]:
                hint = "Move completed inputs out of Scout Inbox to reduce it to 128 entries."
            elif "items" not in jobs:
                hint = "This earlier brief contains totals. The next cycle will list individual files."
            else:
                hint = "No CSV or JSON inputs were found in this cycle. Use Open inbox to add work."
                rows = sorted(jobs["items"], key=lambda row: row["status"] != "held")
                for item in rows:
                    fields = ("name", "operation", "reason" if item["status"] == "held" else "output")
                    if item["status"] not in STATUS or any(not isinstance(item[k], str) for k in fields):
                        raise ValueError("Invalid saved file result.")
        if self.notices is not None:
            self.notices.display(brief, self.pinned, events or ())
        self.rendered_header = header
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", summary)
        self.text.configure(state="disabled")
        self.listing.delete(*self.listing.get_children())
        self.items = {self.listing.insert("", "end", text=row["name"], values=(STATUS[row["status"]],)): row for row in rows}
        self.detail.configure(text=hint)
        if self.items:
            first = next(iter(self.items))
            self.listing.selection_set(first)
            self.listing.focus(first)
            self.selected()
