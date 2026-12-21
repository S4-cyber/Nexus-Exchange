"""Compact live source counts and drill-down over retained Scout activity.

Counts describe the same historical finding rows shown on selection, not the
number of live, verified jobs or the size of the complete lead archive.
"""
from hashlib import sha256
import re

from .neon_visuals import PURPLE, TILE_STYLE, install_source_style, neon_heading, source_icon
from .tile_grid import AdaptiveTileGrid


HOLD_KEY = "scout-activity-review-required"
TILE_NAMES = {
    "sam": "SAM.gov", "ted": "EU TED", "uk_tender": "UK Find a Tender",
    "uk_contracts": "UK Contracts", "canada": "CanadaBuys",
    "usaspending": "US awards (history)",
}
STAGE_NAMES = {
    "Pending": "Queued", "Engaged": "Searching", "Completed": "Last: finished",
    "Skipped": "Last: skipped", "Stopped": "Last: stopped",
    "Needs attention": "Needs attention",
}


def _stages(rows, labels):
    """Only validated source stages in retained newest-first order, one per run and source."""
    seen = set()
    for row in rows:
        key, state, title, _, _ = row
        run, sep, source = key.partition("/")
        if (sep and source in labels and re.fullmatch(r"[0-9a-f]{32}", run)
                and title == labels[source] and state in STAGE_NAMES and key not in seen):
            seen.add(key)
            yield source, row


def latest_source_stages(rows, labels):
    """Newest validated per-source stage row, never a finding or foreign task."""
    if any(row[0] == HOLD_KEY for row in rows):
        return {}
    latest = {}
    for source, row in _stages(rows, labels):
        latest.setdefault(source, row)
    return latest


def source_history(rows, labels):
    """Ten most recent settled stages per source. Attention can include local preflight holds."""
    if any(row[0] == HOLD_KEY for row in rows):
        return {}
    counts = {"Completed": "completed", "Needs attention": "attention",
              "Skipped": "skipped", "Stopped": "stopped"}
    history = {}
    for source, (_, state, _, _, stamp) in _stages(rows, labels):
        if state not in counts:
            continue
        if source not in history:
            history[source] = dict(total=0, completed=0, attention=0, skipped=0, stopped=0,
                                   attention_streak=0, last_completed=None)
        window = history[source]
        if window["total"] == 10:
            continue
        if state == "Needs attention" and window["total"] == window["attention_streak"]:
            window["attention_streak"] += 1
        if state == "Completed" and window["last_completed"] is None:
            window["last_completed"] = stamp
        window[counts[state]] += 1
        window["total"] += 1
    return history


def source_status_hint(source, stages, labels, available, history=None):
    """Retained local diagnostic, with explicit fallback for missing detail."""
    name = TILE_NAMES.get(source, labels[source])
    if not available:
        return name + ": Source activity unavailable. Review Reports or local storage."
    row = stages.get(source)
    if row is None:
        return name + ": No search recorded. Choose Engage to start enabled research."
    _, state, _, detail, stamp = row
    message = (name + " · " + STAGE_NAMES[state] + " · " + stamp[:16].replace("T", " ") +
               " UTC\n" + (detail or "No further detail recorded. Review the latest cycle in Reports."))
    if state == "Needs attention":
        message += " The tile shows retained findings. This run may have stopped before searching."
    window = (history or {}).get(source)
    if window:
        message += (f"\nLast {window['total']} settled · {window['completed']} finished · "
                    f"{window['attention']} needed attention · {window['skipped']} skipped · "
                    f"{window['stopped']} stopped.")
        if window["attention_streak"] > 1:
            message += f" Attention needed {window['attention_streak']} in a row. Review Reports before retrying."
        if state != "Completed":
            stamp = window["last_completed"]
            message += (" Last finish " + stamp[:16].replace("T", " ") + " UTC."
                        if stamp else " No finish in this window.")
    return message


def finding_identity(row, labels):
    """Resolve the exact source and notice ID from a validated activity finding."""
    if not row or len(row) != 5 or row[1] != "Finding":
        return None
    key, _, _, detail, _ = row
    first = detail.split("\n", 1)[0]
    for candidate, label in labels.items():
        prefix = label + " · "
        if first.startswith(prefix):
            notice = first[len(prefix):]
            expected = "finding-" + sha256((candidate + "\0" + notice).encode()).hexdigest()
            if notice and key == expected:
                return candidate, notice
            break
    return None


def project_sources(rows, labels):
    """Partition a newest-first, validated activity snapshot without new I/O.

    The persisted finding key must agree with the source label and notice ID.
    Legacy rows without that identity remain accessible in the full report.
    """
    groups = {source: [] for source in labels}
    if any(row[0] == HOLD_KEY for row in rows):
        return groups, {}, False, 0
    states = {source: row[1] for source, row in latest_source_stages(rows, labels).items()}
    seen, omitted = set(), 0
    for row in rows:
        key, state, title, detail, _ = row
        if state == "Finding":
            identity = finding_identity(row, labels)
            if identity is None:
                omitted += 1
            elif key not in seen:
                groups[identity[0]].append(row)
                seen.add(key)
    return groups, states, True, omitted


class SourceDashboard:
    """One in-place source selector above the existing searchable activity view."""
    def __init__(self, parent, labels, *, activity_factory, on_browse, on_notice=None):
        import tkinter as tk
        from tkinter import ttk
        self.labels = dict(labels)
        self.on_browse = on_browse
        self.on_notice = on_notice
        self.selected_source = None
        self.groups, self.stages, self.available, self.omitted = project_sources([], self.labels)
        self.full = []
        self.stage_rows = {}
        self.history = {}
        self.hover_source = None
        self.focus_source = None
        self.tiles = {}
        root = parent.winfo_toplevel()
        install_source_style(root.nametowidget("."), ttk.Style(root))
        self.icons = {source: source_icon(root, source) for source in self.labels}
        neon_heading(parent, "Opportunity sources").pack(fill="x")
        grid = ttk.Frame(parent)
        grid.pack(fill="x", pady=(2, 2))
        for source in self.labels:
            button = ttk.Button(grid, takefocus=True, style=TILE_STYLE,
                                image=self.icons[source], compound="left",
                                command=lambda s=source: self.select(s))
            self.tiles[source] = button
            button.bind("<Enter>", lambda event, s=source: self.set_hint_source("hover_source", s), add="+")
            button.bind("<Leave>", lambda event: self.set_hint_source("hover_source", None), add="+")
            button.bind("<FocusIn>", lambda event, s=source: self.set_hint_source("focus_source", s), add="+")
            button.bind("<FocusOut>", lambda event: self.set_hint_source("focus_source", None), add="+")
        self.tile_layout = AdaptiveTileGrid(grid, self.tiles.values())
        self.hint = ttk.Label(parent, justify="left", wraplength=450)
        self.hint.pack(fill="x", pady=(0, 2))
        parent.bind("<Configure>", lambda event: self.hint.configure(wraplength=max(160, event.width - 20)), add="+")
        tk.Frame(parent, background=PURPLE, height=2).pack(fill="x", pady=(3, 4))
        self.bar = ttk.Frame(parent)
        self.bar.pack(fill="x")
        self.heading = ttk.Label(self.bar, text="Tasks and work", font=("Segoe UI", 10, "bold"))
        self.heading.pack(side="left")
        self.back = ttk.Button(self.bar, text="Back to tasks", command=lambda: self.select(None))
        self.browse = ttk.Button(self.bar, text="Browse saved notices", command=self.open_saved)
        self.activity = activity_factory(parent)
        if self.on_notice is not None:
            self.activity.tree.bind("<Double-1>", self.open_clicked, add="+")
            self.activity.tree.bind("<Return>", lambda event: self.open_finding(), add="+")
        self.render()

    def display(self, source_rows, full_rows):
        self.groups, self.stages, self.available, self.omitted = project_sources(source_rows, self.labels)
        self.stage_rows = latest_source_stages(source_rows, self.labels)
        self.history = source_history(source_rows, self.labels)
        self.full = full_rows
        self.render()

    def select(self, source):
        if source is not None and source not in self.labels:
            raise ValueError("unknown opportunity source")
        if source != self.selected_source:
            self.selected_source = source
            selection = self.activity.tree.selection()
            if selection:
                self.activity.tree.selection_remove(*selection)
            self.activity.query.set("")
            self.activity.state.set("All statuses")
        self.render()

    def open_saved(self):
        if self.selected_source is not None:
            self.on_browse(self.selected_source)

    def open_clicked(self, event):
        tree = self.activity.tree
        if tree.identify_region(event.x, event.y) in ("tree", "cell"):
            self.open_finding(tree.identify_row(event.y))

    def open_finding(self, iid=None):
        if self.on_notice is None or not self.available:
            return
        if iid is None:
            selection = self.activity.tree.selection()
            iid = selection[0] if selection else ""
        row = self.activity.visible.get(iid)
        identity = finding_identity(row, self.labels)
        if identity is not None and identity[0] == self.selected_source:
            self.on_notice(*identity)

    def set_hint_source(self, attribute, source):
        setattr(self, attribute, source)
        self.render_hint()

    def render_hint(self):
        source = self.hover_source or self.focus_source or self.selected_source
        if source is not None:
            message = source_status_hint(source, self.stage_rows, self.labels, self.available, self.history)
        elif not self.available:
            message = "Source activity unavailable — no counts inferred. Review Reports or local storage."
        else:
            message = ("Counts are retained findings, not verified open jobs. "
                       "Hover or focus a source for its latest status; select to inspect notices. Double-click a finding for details.")
            if self.omitted:
                message += f" {self.omitted} unclassified findings remain in Reports."
        self.hint.configure(text=message)

    def render(self):
        for source, button in self.tiles.items():
            name = TILE_NAMES.get(source, self.labels[source])
            if self.available:
                state = STAGE_NAMES.get(self.stages.get(source), "No search recorded")
                value = f"{len(self.groups[source])} · {state}"
            else:
                value = "— · Unavailable"
            button.configure(text=name + "\n" + value)
            button.state(["selected"] if source == self.selected_source else ["!selected"])
        self.tile_layout.refresh()
        self.render_hint()
        if self.selected_source is None:
            self.heading.configure(text="Tasks and work")
            self.back.pack_forget()
            self.browse.pack_forget()
            rows = [row for row in self.full if row[1] != "Finding"]
        else:
            source = self.selected_source
            rows = self.groups[source]
            count = str(len(rows)) if self.available else "Unavailable"
            self.heading.configure(text=f"{TILE_NAMES.get(source, self.labels[source])} · {count}")
            self.browse.pack(side="right", padx=2)
            self.back.pack(side="right", padx=2)
        self.activity.display(rows)
