"""Compact live source counts and drill-down over retained Scout activity.

Counts describe the same historical finding rows shown on selection, not the
number of live, verified jobs or the size of the complete lead archive.
"""
from hashlib import sha256
import re

from .neon_visuals import PURPLE, TILE_STYLE, install_source_style, neon_heading, source_icon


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


def project_sources(rows, labels):
    """Partition a newest-first, validated activity snapshot without new I/O.

    The persisted finding key must agree with the source label and notice ID.
    Legacy rows without that identity remain accessible in the full report.
    """
    groups = {source: [] for source in labels}
    if any(row[0] == HOLD_KEY for row in rows):
        return groups, {}, False, 0
    states, seen, omitted = {}, set(), 0
    for row in rows:
        key, state, title, detail, _ = row
        if state == "Finding":
            first = detail.split("\n", 1)[0]
            source = None
            for candidate, label in labels.items():
                prefix = label + " · "
                if first.startswith(prefix):
                    notice = first[len(prefix):]
                    expected = "finding-" + sha256((candidate + "\0" + notice).encode()).hexdigest()
                    if notice and key == expected:
                        source = candidate
                    break
            if source is None:
                omitted += 1
            elif key not in seen:
                groups[source].append(row)
                seen.add(key)
        else:
            run, sep, source = key.partition("/")
            if (sep and source in labels and re.fullmatch(r"[0-9a-f]{32}", run)
                    and title == labels[source] and state in STAGE_NAMES):
                states.setdefault(source, state)
    return groups, states, True, omitted


class SourceDashboard:
    """One in-place source selector above the existing searchable activity view."""
    def __init__(self, parent, labels, *, activity_factory, on_browse):
        import tkinter as tk
        from tkinter import ttk
        self.labels = dict(labels)
        self.on_browse = on_browse
        self.selected_source = None
        self.groups, self.stages, self.available, self.omitted = project_sources([], self.labels)
        self.full = []
        self.tiles = {}
        root = parent.winfo_toplevel()
        install_source_style(root.nametowidget("."), ttk.Style(root))
        self.icons = {source: source_icon(root, source) for source in self.labels}
        neon_heading(parent, "Opportunity sources").pack(fill="x")
        grid = ttk.Frame(parent)
        grid.pack(fill="x", pady=(2, 2))
        for i in range(3):
            grid.columnconfigure(i, weight=1, uniform="sources")
        for i, source in enumerate(self.labels):
            button = ttk.Button(grid, takefocus=True, style=TILE_STYLE,
                                image=self.icons[source], compound="left",
                                command=lambda s=source: self.select(s))
            button.grid(row=i // 3, column=i % 3, sticky="ew", padx=2, pady=2)
            self.tiles[source] = button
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
        self.render()

    def display(self, source_rows, full_rows):
        self.groups, self.stages, self.available, self.omitted = project_sources(source_rows, self.labels)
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
        message = "Counts are retained findings, not verified open jobs. Select a source to inspect its list."
        if not self.available:
            message = "Source activity unavailable — no counts inferred. Review Reports or local storage."
        elif self.omitted:
            message += f" {self.omitted} unclassified findings remain in Reports."
        self.hint.configure(text=message)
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
