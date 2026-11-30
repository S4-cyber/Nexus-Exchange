"""Single native Tools pane for an explicit, local counterparty manifest."""
from datetime import datetime, timezone
import sqlite3
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, ttk
from tkinter.scrolledtext import ScrolledText

from .atlas_manifest import review_manifest
from .ocds_parties import inspect_organizations, inspect_archived_organization_batch
from .opportunity_archive import OpportunityArchive
from .deliverable_files import read_selected_csv
from .digital_deliverable import JSON_SOURCE
from .workspace_host import open_workspace


def review_selected_manifest(path, *, halt_check, clock=None, scout_scope=None, archive_path=None):
    """Use the existing guarded local JSON reader; never resolve source URLs."""
    if halt_check() is not False:
        raise PermissionError("HALTED_OR_UNKNOWN")
    raw = read_selected_csv(path, halted=False, halt_check=halt_check,
                            source_format=JSON_SOURCE)
    if halt_check() is not False:
        raise PermissionError("HALTED_OR_UNKNOWN")
    now = datetime.now(timezone.utc) if clock is None else clock()
    if (scout_scope is None) != (archive_path is None):
        raise ValueError("INCOMPLETE_ATLAS_SCOUT_SCOPE")

    def lookup(source, key, evaluated_at):
        if halt_check() is not False:
            raise PermissionError("HALTED_OR_UNKNOWN")
        from .lead_store import LeadStore
        archive = Path(archive_path)
        if archive.is_symlink() or not archive.is_file():
            raise ValueError("ATLAS_SCOUT_ARCHIVE_UNAVAILABLE")
        with LeadStore(archive) as store:
            report = store.browse(now=evaluated_at, source=source, lead_key=key,
                                  limit=1, halted=halt_check())
        if halt_check() is not False:
            raise PermissionError("HALTED_OR_UNKNOWN")
        return report

    result = review_manifest(raw, now=now, halted=halt_check(),
                             scout_scope=scout_scope, lookup=lookup if scout_scope is not None else None)
    if halt_check() is not False:
        raise PermissionError("HALTED_OR_UNKNOWN")
    return result


def review_selected_organizations(path, *, halt_check, clock=None, compiled_archive_path=None):
    """Read only an explicitly selected compiled JSON file through the guarded reader."""
    if halt_check() is not False:
        raise PermissionError("HALTED_OR_UNKNOWN")
    raw = read_selected_csv(path, halted=False, halt_check=halt_check,
                            source_format=JSON_SOURCE)
    if halt_check() is not False:
        raise PermissionError("HALTED_OR_UNKNOWN")
    now = datetime.now(timezone.utc) if clock is None else clock()
    if compiled_archive_path is None:
        result = inspect_organizations(raw, now=now, halted=halt_check())
    else:
        if halt_check() is not False:
            raise PermissionError("HALTED_OR_UNKNOWN")
        with OpportunityArchive.open_read_only(compiled_archive_path) as archive:
            result = inspect_archived_organization_batch(raw, archive=archive,
                                                        now=now, halted=halt_check())
    if halt_check() is not False:
        raise PermissionError("HALTED_OR_UNKNOWN")
    return result


def organizations_text(reviews):
    """Display minimal source claims, not a qualified supplier shortlist."""
    bound = bool(reviews) and all(row.archive_observation_sha256 is not None for row in reviews)
    lines = ["HISTORICAL SOURCE CLAIMS ONLY — NO INDEPENDENT VERIFICATION OR AUTHORITY",
             ("Matched saved normalized compiled observations only; party claims were not archived."
              if bound else "Not linked to a saved Scout observation or an Atlas declaration."),
             "Capacity, classifications, delivery region, consent and identity require separate evidence."]
    for row in reviews:
        lines += ["", "Opportunity key: " + row.opportunity_key,
                  "Release key: " + row.release_key,
                  "Manifest SHA-256: " + row.manifest_sha256,
                  "Source: " + row.source_url,
                  "Retrieved UTC: " + row.retrieved_at.isoformat(),
                  "Published UTC: " + row.published_at.isoformat(),
                  "Hold reasons: " + ", ".join(row.holds)]
        if row.archive_observation_sha256 is not None:
            lines.append("Saved compiled observation SHA-256: " + row.archive_observation_sha256)
        for claim in row.claims:
            lines.append(claim.role + " / " + claim.scheme + " / " + claim.organization_key)
    return "\n".join(lines)


def _party_text(label, party):
    return [label + ": " + party.name, "Identity: " + party.scheme + " / " + party.identifier,
            "Source: " + party.source_url, "Observed UTC: " + party.observed_at.isoformat(),
            "Declared capacity: " + str(party.capacity) + " " + party.currency,
            "Roles: " + ", ".join(party.roles), "Regions: " + ", ".join(party.regions),
            "Classifications: " + ", ".join(a + ":" + b for a, b in party.classifications)]


def details_text(report, row=None):
    op = report.opportunity
    lines = ["HISTORICAL DECLARATIONS ONLY — NO INDEPENDENT VERIFICATION OR AUTHORITY",
             "Manifest SHA-256: " + report.manifest_sha256,
             "Evaluated UTC: " + report.evaluated_at.isoformat(),
             "Opportunity: " + op.title, "Opportunity key: " + op.key,
             "Source: " + op.source_url, "Retrieved UTC: " + op.retrieved_at.isoformat(),
             "Deadline UTC: " + (op.deadline.isoformat() if op.deadline else "Unknown"),
             "Declared value: " + (str(op.amount) + " " + op.currency if op.amount is not None else "Unknown"),
             "Required region: " + report.region,
             "Required classifications: " + ", ".join(a + ":" + b for a, b in report.classifications),
             "", *_party_text("Declared buyer", report.buyer)]
    if report.scout_observation_sha256 is not None:
        lines += ["", "Saved Scout observation SHA-256: " + report.scout_observation_sha256,
                  "Scout blockers: " + ", ".join(report.scout_blockers),
                  "Historical archive linkage only; buyer and supplier declarations are not verified.",
                  "No verified opportunity value; every candidate remains held."]
    if row is not None:
        lines += ["", *_party_text("Declared supplier", row.supplier),
                  "Review disposition: " + ("Eligible / unverified" if row.eligible_for_review else "Held"),
                  "Hold reasons: " + (", ".join(row.reasons) or "None from declaration screening")]
    return "\n".join(lines)


def open_atlas_window(parent, *, halt_check, busy_check, select_file=None,
                      scout_scope=None, archive_path=None, compiled_archive_path=None):
    window, content = open_workspace(parent, "Nexus Exchange | Atlas counterparty review", 900, 720)
    ttk.Label(content, text="ATLAS — Counterparty declarations", font=("Segoe UI", 18)).pack(pady=8)
    instruction = ("Choose a party-only Atlas Scout declarations JSON file (up to 256 KiB). "
                   "Selected Scout observation: " + scout_scope[2] + ". All candidates remain held."
                   if scout_scope is not None else
                   "Choose one local Atlas JSON manifest (up to 256 KiB). All declarations remain unverified; no outreach or commercial actions.")
    ttk.Label(content, text=instruction, wraplength=760, justify="left").pack(anchor="w", padx=12, pady=4)
    status = ttk.Label(content, text="No manifest reviewed.", wraplength=760, justify="left")
    actions = ttk.Frame(content)
    actions.pack(fill="x", padx=12, pady=5)
    status.pack(anchor="w", padx=12, pady=3)
    listing = ttk.Frame(content)
    listing.pack(fill="x", padx=12, pady=5)
    tree = ttk.Treeview(listing, columns=("supplier", "disposition", "reasons", "observed"),
                        show="headings", height=9, selectmode="browse")
    for col, label, width in (("supplier", "Declared supplier", 220), ("disposition", "Review disposition", 155),
                              ("reasons", "Hold reasons", 85), ("observed", "Observed UTC", 225)):
        tree.heading(col, text=label)
        tree.column(col, width=width, anchor="w")
    scroll = ttk.Scrollbar(listing, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    tree.pack(side="left", fill="x", expand=True)
    details = ScrolledText(content, height=14, wrap="word", state="disabled")
    details.pack(fill="both", expand=True, padx=12, pady=8)
    report = None
    rows = {}

    def write_details(text):
        details.configure(state="normal")
        details.delete("1.0", "end")
        details.insert("1.0", text)
        details.configure(state="disabled")

    def clear():
        nonlocal report
        report = None
        rows.clear()
        for item in tree.get_children():
            tree.delete(item)
        write_details("")

    def display(_event=None):
        if report is not None:
            selected = tree.selection()
            write_details(details_text(report, rows.get(selected[0]) if selected else None))

    def load():
        nonlocal report
        if halt_check() is not False or busy_check() is not False:
            clear()
            status.configure(text="Halted or busy. Resume or finish the current task first.")
            return
        picker = filedialog.askopenfilename if select_file is None else select_file
        path = picker(parent=window, filetypes=[("Atlas review manifest", "*.json")])
        if halt_check() is not False or busy_check() is not False:
            clear()
            status.configure(text="Halted or busy. No manifest reviewed.")
            return
        if not path:
            return
        clear()
        try:
            result = review_selected_manifest(path, halt_check=lambda: halt_check() is not False or busy_check() is not False,
                                              scout_scope=scout_scope, archive_path=archive_path)
        except (OSError, ValueError, TypeError, RecursionError, sqlite3.Error):
            status.configure(text="Manifest unavailable or rejected. Check the Atlas schema, file limits and current Scout selection.")
            return
        report = result
        for row in result.rows:
            key = row.supplier.key
            rows[key] = row
            tree.insert("", "end", iid=key, values=(row.supplier.name,
                        "Eligible / unverified" if row.eligible_for_review else "Held",
                        len(row.reasons), row.supplier.observed_at.isoformat()))
        eligible = sum(row.eligible_for_review for row in result.rows)
        status.configure(text=f"Historical snapshot: {eligible} eligible for review / {len(result.rows)} declarations; "
                              f"{len(result.rows)-eligible} held. Reopen the manifest for fresh screening.")
        if rows:
            tree.selection_set(next(iter(rows)))
        display()

    def load_organizations(match_archive=False):
        if halt_check() is not False or busy_check() is not False:
            clear()
            status.configure(text="Halted or busy. No organization claims reviewed.")
            return
        picker = filedialog.askopenfilename if select_file is None else select_file
        path = picker(parent=window, filetypes=[("Compiled procurement manifest", "*.json")])
        if halt_check() is not False or busy_check() is not False:
            clear()
            status.configure(text="Halted or busy. No organization claims reviewed.")
            return
        if not path:
            return
        clear()
        try:
            reviews = review_selected_organizations(path,
                halt_check=lambda: halt_check() is not False or busy_check() is not False,
                compiled_archive_path=compiled_archive_path if match_archive else None)
        except (OSError, ValueError, TypeError, RecursionError, sqlite3.Error):
            status.configure(text=("Compiled archive comparison unavailable or rejected. "
                                   "Every selected release must match the saved normalized observation."
                                   if match_archive else
                                   "Compiled manifest unavailable or rejected. Check schema and file limits."))
            return
        status.configure(text=f"Historical source claims: {len(reviews)} snapshots / "
                              f"{sum(len(row.claims) for row in reviews)} identity claims. "
                              + ("All normalized observations matched; " if match_archive else "")
                              + "not a qualified shortlist; all claims remain unverified.")
        write_details(organizations_text(reviews))

    ttk.Button(actions, text="Review local manifest", command=load).pack(side="left")
    if scout_scope is None:
        ttk.Button(actions, text="Inspect compiled organizations (256 KiB)", command=load_organizations).pack(side="left", padx=5)
        if compiled_archive_path is not None:
            ttk.Button(actions, text="Match compiled archive",
                       command=lambda: load_organizations(True)).pack(side="left", padx=5)
    tree.bind("<<TreeviewSelect>>", display)
    return window
