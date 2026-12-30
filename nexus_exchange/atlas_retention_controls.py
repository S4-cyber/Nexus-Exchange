"""Native, transient confirmation surface for one local organization receipt."""
import sqlite3
from tkinter import messagebox, ttk

from .atlas_memory_retain import ReceiptPreview
from .desktop_selection import selection_index


_ERRORS = (OSError, ValueError, TypeError, RecursionError, sqlite3.Error)


def preview_text(preview):
    lines = ["HISTORICAL SOURCE CLAIMS ONLY — NO INDEPENDENT VERIFICATION OR AUTHORITY",
             "Opportunity key: " + preview.opportunity_key,
             "Manifest SHA-256: " + preview.manifest_sha256,
             "Saved observation SHA-256: " + preview.observation_sha256,
             "Only hashed organization identifiers, roles and schemes are retained.", ""]
    lines.extend(role + " / " + scheme + " / " + key for key, scheme, role in preview.claims)
    return "\n".join(lines)


class RetentionControls:
    previews: tuple[ReceiptPreview, ...]
    displayed: ReceiptPreview | None

    def __init__(self, parent, *, window, status, write_details, clear_workspace, blocked,
                 select_file, preview, retain, render_receipt, confirm=None):
        self.window = window
        self.status = status
        self.write_details = write_details
        self.clear_workspace = clear_workspace
        self.blocked = blocked
        self.select_file = select_file
        self.preview = preview
        self.retain = retain
        self.render_receipt = render_receipt
        self.confirm = messagebox.askyesno if confirm is None else confirm
        self.frame = ttk.Frame(parent)
        ttk.Button(self.frame, text="Preview retention", command=self.load).pack(side="left")
        self.selector = ttk.Combobox(self.frame, state="readonly", width=34)
        self.selector.pack(side="left", padx=5, fill="x", expand=True)
        self.selector.bind("<<ComboboxSelected>>", self.show_selection)
        self.save_button = ttk.Button(self.frame, text="Retain selected receipt", command=self.save)
        self.save_button.pack(side="left")
        self.clear()
        window.bind("<Unmap>", self.hidden, add="+")

    def clear(self):
        self.generation = object()
        self.pending = False
        self.confirming = False
        self.path = None
        self.previews = ()
        self.displayed = None
        self.selector.set("")
        self.selector.configure(values=())
        self.save_button.state(("disabled",))

    def invalidate(self):
        if self.pending or self.previews or self.confirming:
            self.clear_workspace()
            self.status.configure(text="Retention preview cleared. No receipt retained.")

    def hidden(self, event):
        if event.widget is self.window:
            self.invalidate()

    def load(self):
        self.clear_workspace()
        if self.blocked() is not False:
            self.status.configure(text="Halted or busy. No receipt previewed.")
            return
        token = self.generation
        self.pending = True
        path = self.select_file(parent=self.window, filetypes=[("Compiled procurement manifest", "*.json")])
        if not self.window.winfo_exists() or token is not self.generation:
            return
        self.pending = False
        if self.blocked() is not False or not path:
            self.clear_workspace()
            self.status.configure(text="No receipt previewed.")
            return
        try:
            previews = self.preview(path, halt_check=self.blocked)
        except _ERRORS:
            self.status.configure(text="Retention preview rejected or unavailable. Check manifest and saved archive.")
            return
        if self.blocked() is not False or token is not self.generation:
            self.clear_workspace()
            self.status.configure(text="Runtime or preview changed. No receipt previewed.")
            return
        self.path, self.previews = path, previews
        self.selector.configure(values=tuple(f"{i+1}: {p.opportunity_key[:12]} / {len(p.claims)} claims"
                                             for i, p in enumerate(previews)))
        self.status.configure(text=f"{len(previews)} matched historical previews. Select exactly one to inspect.")

    def selected(self):
        index = selection_index(self.selector)
        return self.previews[index] if 0 <= index < len(self.previews) else None

    def show_selection(self, _event=None):
        if not self.previews:
            return
        if self.blocked() is not False:
            self.invalidate()
            return
        self.generation = object()
        self.displayed = self.selected()
        if self.displayed is None:
            self.save_button.state(("disabled",))
            self.write_details("")
            return
        self.write_details(preview_text(self.displayed))
        self.status.configure(text="Selected historical claims. Retention requires explicit confirmation.")
        self.save_button.state(("!disabled",))

    def save(self):
        if self.confirming:
            return
        if self.blocked() is not False:
            self.invalidate()
            return
        # Snapshot what the user actually reviewed. The picker and detail
        # panel can change independently while Tk runs a modal event loop.
        selected = self.displayed
        if selected is None or self.selected() is not selected:
            self.status.configure(text="Select and review one exact preview first.")
            return
        path, token = self.path, self.generation
        self.confirming = True
        self.save_button.state(("disabled",))
        approved = self.confirm("Retain one historical receipt",
            "Store these minimal unverified claims locally? No raw source, contact data or commercial authority. "
            "Recall is limited to 30 days and the exact saved observation; expired records require explicit removal.\n\n"
            "Opportunity key: " + selected.opportunity_key + "\nManifest SHA-256: " + selected.manifest_sha256
            + "\nSaved observation SHA-256: " + selected.observation_sha256,
            parent=self.window.winfo_toplevel(), default=messagebox.NO)
        if not self.window.winfo_exists():
            return
        if (self.blocked() is not False or token is not self.generation
                or self.displayed is not selected or self.selected() is not selected):
            self.clear_workspace()
            self.status.configure(text="Selection or runtime changed. No receipt retained.")
            return
        self.clear_workspace()
        if approved is not True:
            self.status.configure(text="Retention cancelled. No receipt retained.")
            return
        try:
            result = self.retain(path, preview=selected, approved=approved, halt_check=self.blocked)
        except _ERRORS:
            self.status.configure(text="Retention rejected or unavailable. Preview again to recheck evidence.")
            return
        self.status.configure(text="Historical unverified receipt retained. List stored receipts to refresh.")
        self.write_details(self.render_receipt(result))
