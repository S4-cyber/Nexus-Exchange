"""Single native Tools pane for an explicit, local counterparty manifest."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import re
import sqlite3
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from .atlas import Candidate
from .desktop_selection import selection_index
from .atlas_manifest import MAX_BYTES, _number, _pairs, review_manifest
from .ocds_parties import (inspect_organizations, inspect_archived_organization_batch,
                           correlate_archived_declarations)
from .opportunity_archive import OpportunityArchive
from .organization_memory import list_claim_receipt_keys
from .atlas_memory_recall import review_claim_receipt, claim_receipt_text
from .atlas_memory_revoke import revoke_selected_receipt
from .atlas_memory_retain import preview_selected_receipts, retain_selected_receipt
from .atlas_retention_controls import RetentionControls
from .atlas_sec_controls import SecEvidenceControls
from .atlas_sec_candidate import SecCandidateControls
from .atlas_sec_selected import review_selected_sec_evidence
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


CORRELATION_FORMAT = "nexus-atlas-compiled-declarations-v1"
_CORRELATION_FIELDS = {"format", "opportunity_key", "compiled_manifest_sha256",
                       "archive_observation_sha256", "buyer", "suppliers",
                       "classifications", "region"}


def parse_correlation_declarations(raw):
    """Strictly parse a party-only declaration bound to an explicit historical scope."""
    if type(raw) is not bytes or not 1 <= len(raw) <= MAX_BYTES:
        raise ValueError("ATLAS_DECLARATION_SIZE_OR_TYPE")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs,
                          parse_int=_number, parse_float=_number, parse_constant=_number)
    except (ValueError, RecursionError):
        raise ValueError("INVALID_ATLAS_CORRELATION_JSON") from None
    if (type(data) is not dict or set(data) != _CORRELATION_FIELDS
            or data["format"] != CORRELATION_FORMAT):
        raise ValueError("INVALID_ATLAS_CORRELATION_DECLARATIONS")
    for key in ("opportunity_key", "compiled_manifest_sha256", "archive_observation_sha256"):
        if type(data[key]) is not str or not re.fullmatch("[0-9a-f]{64}", data[key]):
            raise ValueError("INVALID_ATLAS_CORRELATION_SCOPE")
    return data


def review_selected_correlation(compiled_path, declaration_path, *, compiled_archive_path,
                                halt_check, clock=None):
    """Explicit two-file review with an existing read-only archive; never writes."""
    def check():
        if halt_check() is not False:
            raise PermissionError("HALTED_OR_UNKNOWN")
    check()
    if compiled_archive_path is None:
        raise ValueError("COMPILED_ARCHIVE_UNAVAILABLE")
    raw = read_selected_csv(compiled_path, halted=False, halt_check=halt_check,
                            source_format=JSON_SOURCE)
    check()
    declaration_raw = read_selected_csv(declaration_path, halted=False, halt_check=halt_check,
                                        source_format=JSON_SOURCE)
    check()
    data = parse_correlation_declarations(declaration_raw)
    if sha256(raw).hexdigest() != data["compiled_manifest_sha256"]:
        raise ValueError("ATLAS_COMPILED_MANIFEST_CHANGED")
    now = datetime.now(timezone.utc) if clock is None else clock()
    check()
    with OpportunityArchive.open_read_only(compiled_archive_path) as archive:
        result = correlate_archived_declarations(raw, opportunity_key=data["opportunity_key"],
            archive=archive, buyer_raw=data["buyer"], supplier_raws=data["suppliers"],
            classifications=data["classifications"], region=data["region"],
            now=now, halted=halt_check())
        if result.evidence.archive_observation_sha256 != data["archive_observation_sha256"]:
            raise ValueError("ATLAS_COMPILED_OBSERVATION_CHANGED")
    check()
    return result, sha256(declaration_raw).hexdigest()


def review_claim_receipt_keys(*, compiled_archive_path, halt_check, clock=None):
    """Read local receipt handles only; no file picker, source or payload access."""
    if halt_check() is not False:
        raise PermissionError("ORGANIZATION_MEMORY_HALTED")
    if compiled_archive_path is None:
        raise ValueError("COMPILED_ARCHIVE_REQUIRED")
    now = datetime.now(timezone.utc) if clock is None else clock()
    with OpportunityArchive.open_read_only(compiled_archive_path) as archive:
        result = list_claim_receipt_keys(archive=archive, now=now, approved=True,
                                         halted=halt_check())
    if halt_check() is not False:
        raise PermissionError("ORGANIZATION_MEMORY_HALTED")
    return result


def claim_receipt_keys_text(keys):
    lines = ["Stored receipt handles only — not validated or recallable claims.",
             "Expired, superseded or corrupt-payload receipts may appear.",
             "No identity verification or commercial authority.", ""]
    for key, manifest in keys:
        lines.extend(("Opportunity key: " + key, "Manifest SHA-256: " + manifest, ""))
    return "\n".join(lines)


def correlation_text(result, declaration_sha256):
    """Minimal held-only review; no raw declaration identity or contact data."""
    lines = ["HISTORICAL ROLE CORRELATION ONLY — ALL CANDIDATES HELD",
             "NO INDEPENDENT VERIFICATION OR AUTHORITY",
             "Declaration SHA-256: " + declaration_sha256,
             organizations_text((result.evidence,)),
             "", "Buyer key: " + result.buyer_key,
             "Buyer role asserted: " + ("yes" if result.buyer_role_asserted else "no")]
    for supplier in result.suppliers:
        lines += ["", "Supplier key: " + supplier.organization_key,
                  "Supplier role asserted: " + ("yes" if supplier.supplier_role_asserted else "no"),
                  "Review disposition: Held", "Hold reasons: " + ", ".join(supplier.holds)]
    return "\n".join(lines)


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
                      scout_scope=None, archive_path=None, compiled_archive_path=None,
                      confirm_revoke=None, confirm_retention=None, confirm_sec=None,
                      dispatch_sec=None, confirm_sec_provider=None, ask_sec_requester=None,
                      council_review=None, council_plans=None, council_inquiry=None,
                      history_discovery=None, history_review=None):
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
    rows: dict[str, Candidate] = {}
    memory_keys = ()
    receipt_selector: ttk.Combobox | None = None
    retention_controls = None
    sec_controls = None

    def write_details(text):
        details.configure(state="normal")
        details.delete("1.0", "end")
        details.insert("1.0", text)
        details.configure(state="disabled")

    def clear():
        nonlocal report, memory_keys
        report = None
        rows.clear()
        memory_keys = ()
        if retention_controls is not None:
            retention_controls.clear()
        if sec_controls is not None:
            sec_controls.clear()
        if receipt_selector is not None:
            receipt_selector.set("")
            receipt_selector.configure(values=())
        for item in tree.get_children():
            tree.delete(item)
        write_details("")

    def display(_event=None):
        if report is not None:
            selected = tree.selection()
            write_details(details_text(report, rows.get(selected[0]) if selected else None))

    def load():
        nonlocal report
        if sec_controls is not None:
            sec_controls.invalidate()
        if retention_controls is not None:
            retention_controls.invalidate()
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
        if sec_controls is not None:
            sec_controls.invalidate()
        if retention_controls is not None:
            retention_controls.invalidate()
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

    def load_correlation():
        if sec_controls is not None:
            sec_controls.invalidate()
        if retention_controls is not None:
            retention_controls.invalidate()
        def blocked():
            return halt_check() is not False or busy_check() is not False
        if blocked():
            clear()
            status.configure(text="Halted or busy. No role correlation reviewed.")
            return
        picker = filedialog.askopenfilename if select_file is None else select_file
        compiled = picker(parent=window, filetypes=[("Compiled procurement manifest", "*.json")])
        if blocked():
            clear()
            status.configure(text="Halted or busy. No role correlation reviewed.")
            return
        if not compiled:
            return
        declarations = picker(parent=window, filetypes=[("Atlas compiled declarations", "*.json")])
        if blocked():
            clear()
            status.configure(text="Halted or busy. No role correlation reviewed.")
            return
        if not declarations:
            return
        clear()
        try:
            result, digest = review_selected_correlation(compiled, declarations,
                compiled_archive_path=compiled_archive_path, halt_check=blocked)
        except (OSError, ValueError, TypeError, RecursionError, sqlite3.Error):
            status.configure(text="Role correlation rejected. Check both manifests, exact scope digests and the saved archive.")
            return
        status.configure(text=f"Historical role correlation: {len(result.suppliers)} supplier declarations; all held.")
        write_details(correlation_text(result, digest))

    def load_claim_receipt_keys():
        nonlocal memory_keys
        if receipt_selector is None:
            return
        clear()
        try:
            keys = review_claim_receipt_keys(compiled_archive_path=compiled_archive_path,
                halt_check=lambda: halt_check() is not False or busy_check() is not False)
        except (OSError, ValueError, TypeError, RecursionError, sqlite3.Error):
            status.configure(text="Stored receipt inventory unavailable or rejected. Check archive and halt state.")
            return
        memory_keys = keys
        receipt_selector.configure(values=tuple(
            f"{index + 1}: {key[:12]} / {manifest[:12]}"
            for index, (key, manifest) in enumerate(keys)))
        status.configure(text=f"Historical memory: {len(keys)} stored receipt handles; not verified claims.")
        write_details(claim_receipt_keys_text(keys))

    def selected_receipt():
        if receipt_selector is None:
            return None
        index = selection_index(receipt_selector)
        return memory_keys[index] if 0 <= index < len(memory_keys) else None

    def show_receipt_selection(_event=None):
        if sec_controls is not None:
            sec_controls.invalidate()
        if halt_check() is not False or busy_check() is not False:
            clear()
            status.configure(text="Halted or busy. No stored claims recalled.")
            return
        selected = selected_receipt()
        if selected is not None:
            status.configure(text="Selected exact receipt. Recall or explicitly remove this stored receipt.")
            write_details(claim_receipt_keys_text((selected,)))

    def recall_selected_claim():
        if sec_controls is not None:
            sec_controls.invalidate()
        if retention_controls is not None:
            retention_controls.invalidate()
        if halt_check() is not False or busy_check() is not False:
            clear()
            status.configure(text="Halted or busy. No stored claims recalled.")
            return
        selected = selected_receipt()
        write_details("")
        if selected is None:
            status.configure(text="List and select a stored receipt first.")
            return
        try:
            result = review_claim_receipt(compiled_archive_path=compiled_archive_path,
                opportunity_key=selected[0], manifest_sha256=selected[1], approved=True,
                halt_check=lambda: halt_check() is not False or busy_check() is not False)
        except (OSError, ValueError, TypeError, RecursionError, sqlite3.Error):
            status.configure(text="Stored receipt recall rejected or unavailable. No claims recalled.")
            return
        status.configure(text=("Historical unverified claims recalled." if result is not None
                               else "Stored receipt unavailable; no claims recalled."))
        write_details(claim_receipt_text(result))
        if sec_controls is not None:
            sec_controls.set_receipt(result)

    def remove_selected_claim():
        if sec_controls is not None:
            sec_controls.invalidate()
        if retention_controls is not None:
            retention_controls.invalidate()
        def blocked():
            return halt_check() is not False or busy_check() is not False

        if blocked():
            clear()
            status.configure(text="Halted or busy. No receipt removed.")
            return
        selected = selected_receipt()
        write_details("")
        if selected is None:
            status.configure(text="List and select a stored receipt first.")
            return
        write_details(claim_receipt_keys_text((selected,)))
        confirm = messagebox.askyesno if confirm_revoke is None else confirm_revoke
        approved = confirm("Remove one stored receipt",
            "Logically delete this exact local receipt? No observation or source will be deleted. "
            "This is not secure erasure or backup deletion.\n\n"
            "Opportunity key: " + selected[0] + "\nManifest SHA-256: " + selected[1],
            parent=window.winfo_toplevel(), default=messagebox.NO)
        if not window.winfo_exists():
            return
        if blocked() or selected_receipt() != selected:
            clear()
            status.configure(text="Receipt selection or runtime changed. No receipt removed.")
            return
        if approved is not True:
            status.configure(text="Removal cancelled. No receipt removed.")
            return
        clear()
        try:
            deleted = revoke_selected_receipt(compiled_archive_path=compiled_archive_path,
                opportunity_key=selected[0], manifest_sha256=selected[1],
                approved=approved, halt_check=blocked)
        except (OSError, ValueError, TypeError, sqlite3.Error):
            status.configure(text="Receipt removal rejected or unavailable. List stored receipts to recheck.")
            return
        result_text = ("Removed one local receipt. Observations preserved."
                       if deleted == 1 else "Receipt already absent. No receipt removed.")
        status.configure(text=result_text + " List stored receipts to refresh.")
        write_details(result_text + "\nLogical deletion only; not secure erasure or backup cleanup.")

    ttk.Button(actions, text="Review local manifest", command=load).pack(side="left")
    if scout_scope is None:
        ttk.Button(actions, text="Inspect compiled organizations (256 KiB)", command=load_organizations).pack(side="left", padx=5)
        if compiled_archive_path is not None:
            ttk.Button(actions, text="Match compiled archive",
                       command=lambda: load_organizations(True)).pack(side="left", padx=5)
            ttk.Button(content, text="Correlate archived declarations",
                       command=load_correlation).pack(before=listing, anchor="w", padx=12, pady=3)
            memory_actions = ttk.Frame(content)
            memory_actions.pack(before=listing, fill="x", padx=12, pady=3)
            ttk.Button(memory_actions, text="List stored organization receipts",
                       command=load_claim_receipt_keys).pack(side="left")
            receipt_selector = ttk.Combobox(memory_actions, state="readonly", width=36)
            receipt_selector.pack(side="left", padx=5, fill="x", expand=True)
            receipt_selector.bind("<<ComboboxSelected>>", show_receipt_selection)
            ttk.Button(memory_actions, text="Recall stored claims",
                       command=recall_selected_claim).pack(side="left")
            ttk.Button(content, text="Remove selected receipt",
                       command=remove_selected_claim).pack(before=listing, anchor="w", padx=12, pady=3)

            def provider_current():
                if not window.winfo_exists() or halt_check() is not False:
                    return False
                host = getattr(window, "host", None)
                return host is None or bool(host.stack and host.stack[-1] is window
                    and host.tabs.select() == str(host.page))

            def retention_blocked():
                return not provider_current() or busy_check() is not False

            retention_controls = RetentionControls(content, window=window, status=status,
                write_details=write_details, clear_workspace=clear, blocked=retention_blocked,
                select_file=filedialog.askopenfilename if select_file is None else select_file,
                preview=lambda path, **kwargs: preview_selected_receipts(
                    path, compiled_archive_path=compiled_archive_path, **kwargs),
                retain=lambda path, **kwargs: retain_selected_receipt(
                    path, compiled_archive_path=compiled_archive_path, **kwargs),
                render_receipt=claim_receipt_text, confirm=confirm_retention)
            retention_controls.frame.pack(before=listing, fill="x", padx=12, pady=3)
            sec_controls = SecEvidenceControls(content, window=window, status=status,
                write_details=write_details, blocked=retention_blocked,
                scope_current=lambda receipt: selected_receipt() ==
                    (receipt.opportunity_key, receipt.manifest_sha256),
                select_file=filedialog.askopenfilename if select_file is None else select_file,
                review=lambda path, **kwargs: review_selected_sec_evidence(
                    path, compiled_archive_path=compiled_archive_path, **kwargs),
                confirm=confirm_sec, provider_current=provider_current,
                dispatch=(None if dispatch_sec is None else lambda **kwargs: dispatch_sec(
                    compiled_archive_path=compiled_archive_path, **kwargs)),
                confirm_provider=confirm_sec_provider, ask_requester=ask_sec_requester)
            sec_controls.frame.pack(before=listing, fill="x", padx=12, pady=3)
            if dispatch_sec is not None:
                candidates = SecCandidateControls(content, window=window, status=status,
                    write_details=write_details, blocked=retention_blocked,
                    scope_current=lambda receipt: selected_receipt() ==
                        (receipt.opportunity_key, receipt.manifest_sha256),
                    select_file=filedialog.askopenfilename if select_file is None else select_file,
                    read_qualification=lambda compiled, declarations, **kwargs:
                        review_selected_correlation(compiled, declarations,
                            compiled_archive_path=compiled_archive_path, **kwargs),
                    compiled_archive_path=compiled_archive_path, council_review=council_review,
                    council_plans=council_plans, council_inquiry=council_inquiry,
                    history_discovery=history_discovery, history_review=history_review)
                sec_controls.candidate_controls = candidates
                candidates.frame.pack(before=listing, fill="x", padx=12, pady=3)
    tree.bind("<<TreeviewSelect>>", display)
    return window
