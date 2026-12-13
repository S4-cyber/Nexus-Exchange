"""Optional account onboarding on the desktop. Provider secrets never enter a report."""
from datetime import datetime, timezone
import os
import re
from time import time
from tkinter import ttk, simpledialog, messagebox
from . import account_providers as api
from .account_vault import AccountVault, _validate_zoho, sam_renewal_status
from .zoho_session import probe_mailbox
from .consent_callback import listener, receive

LABELS = {"bank": "Bank balance", "docusign": "DocuSign", "sam": "SAM.gov", "zoho": "Diplomat · Zoho Mail"}


def install(parent, directory, submit, blocked, open_browser):
    vault = AccountVault(directory)
    statuses = {}
    def status(kind):
        try:
            record = vault.load(kind)
            if record is None:
                return "Optional · disconnected"
            if kind == "zoho":
                return "Saved locally · read test required · sending disabled"
            if kind == "docusign":
                return "Consent verified" if record["expires"] > time() else "Consent expired · reconnect"
            if kind == "bank":
                if record.get("available") is not None and 0 <= time() - record["as_of"] <= 86400:
                    return "Balance available for planning"
                return "Linked · planning needs one fresh USD available balance"
            return sam_renewal_status(record, datetime.now(timezone.utc).date())[1]
        except (OSError, ValueError, KeyError, TypeError):
            return "Protected record unavailable · reconnect"

    def refresh():
        for kind, label in statuses.items():
            label.configure(text=status(kind))

    def forget(kind):
        if blocked():
            feedback.configure(text="Wait for the current task to finish, or use Emergency halt.")
        elif messagebox.askyesno("Forget " + LABELS[kind], "Remove this connection from this device? You can also revoke access at the provider.", parent=parent):
            if blocked():
                feedback.configure(text="An operation is in progress. Try again when it finishes.")
                return
            try:
                vault.forget(kind)
                feedback.configure(text="Connection removed from this device.")
            except OSError:
                feedback.configure(text="Windows could not remove the saved connection.")
            refresh()

    def ask(label, prompt, **kwargs):
        return simpledialog.askstring(label, prompt, parent=parent, **kwargs)

    def zoho_ready():
        if blocked():
            feedback.configure(text="An operation is in progress. Try again when it finishes.")
            return False
        if os.name != "nt":
            feedback.configure(text="Protected account setup is available in the Windows application.")
            return False
        return True

    def zoho_submit(work):
        def done(message):
            refresh()
            feedback.configure(text=message)
        if submit(work, done, resume_allowed=False):
            feedback.configure(text="Updating Diplomat account…")

    def setup_zoho():
        if not zoho_ready():
            return
        label = LABELS["zoho"]
        record = {"version": 1, "region": "US"}
        for key, prompt in (
            ("email", "Primary US Zoho mailbox address (not an alias)."),
            ("client_id", "Paste your US Zoho Self Client ID."),
            ("client_secret", "Paste your Self Client secret. Stored locally using Windows protection."),
            ("refresh_token", "Paste the existing refresh token for read-only account and message-list access. Do not paste an access token."),
        ):
            value = ask(label, prompt, **({"show": "•"} if key != "email" else {}))
            if not value:
                return
            record[key] = value.strip()
        try:
            _validate_zoho(record)
        except ValueError:
            feedback.configure(text="Invalid Zoho record. Check the US mailbox and credentials.")
            return
        if not zoho_ready():
            return
        def work(stopped):
            if stopped() is not False:
                raise PermissionError
            vault.save("zoho", record)
            return "Zoho credentials saved locally. No provider request made. Use Test Zoho read to verify access."
        zoho_submit(work)

    def test_zoho():
        if not zoho_ready():
            return
        try:
            record = _validate_zoho(vault.load("zoho")).copy()
        except (OSError, ValueError, TypeError):
            feedback.configure(text="Set up a valid protected Zoho account first.")
            return
        if not messagebox.askyesno("Authorize one Zoho read",
                "Selected primary mailbox: " + record["email"] + "\n\n"
                "Allow one US OAuth renewal, account discovery and one message-list page (up to 10 references)? "
                "Only a count is displayed. No sending, message storage or standing permission.", parent=parent):
            return
        if not zoho_ready():
            return
        def work(stopped):
            denied = False
            def scoped_stop():
                nonlocal denied
                if denied:
                    return True
                try:
                    if stopped() is False and _validate_zoho(vault.load("zoho")) == record and stopped() is False:
                        return False
                except Exception:
                    pass
                denied = True
                return True
            if scoped_stop():
                raise PermissionError
            result = probe_mailbox(vault, expected_email=record["email"], approved=True,
                                   halt_check=scoped_stop, limit=10)
            if scoped_stop():
                raise PermissionError
            return f"Zoho read succeeded: {result.count} references on one page. Not a total inbox count. Sending disabled."
        zoho_submit(work)

    def connect(kind):
        if blocked():
            feedback.configure(text="An operation is in progress. Try again when it finishes.")
            return
        if os.name != "nt":
            feedback.configure(text="Protected account setup is available in the Windows application.")
            return
        label = LABELS[kind]
        server = None
        if kind == "bank":
            value = ask(label, "Paste your SimpleFIN Bridge setup token for read-only balances. Share one USD operating account to use a planning ceiling. Provider fees may apply.", show="•")
            if not value:
                return
            def work(stopped):
                record = api.claim_bank(value.strip())
                if stopped():
                    raise PermissionError
                vault.save(kind, record)  # A one-time claim survives a later balance failure.
                from .engagement import read_bank
                read_bank(vault, stopped, datetime.now(timezone.utc))
                return "Bank linked. You can manage or revoke provider access at SimpleFIN."
        elif kind == "sam":
            key = ask(label, "Enter your SAM.gov public API key. Scout uses it for read-only opportunity searches.", show="•")
            if not key:
                return
            key = key.strip()
            if not re.fullmatch(r"[A-Za-z0-9_-]{8,256}", key):
                feedback.configure(text="Enter a valid SAM.gov API key.")
                return
            renewed = ask(label, "Enter the date you last generated or renewed this key (YYYY-MM-DD, UTC). Leave blank if unknown. Do not enter today's date just because you saved an older key.")
            if renewed is None:
                return
            record = {"key": key}
            if renewed.strip():
                record["renewed_on"] = renewed.strip()
            state, detail = sam_renewal_status(record, datetime.now(timezone.utc).date())
            if state == "invalid":
                feedback.configure(text="Enter a real, non-future date in YYYY-MM-DD format, or leave it blank.")
                return
            if blocked():
                feedback.configure(text="An operation is in progress. Try again when it finishes.")
                return
            def work(stopped):
                def permit():
                    if stopped() is not False:
                        raise PermissionError
                permit()
                vault.save(kind, record, before_replace=permit)
                return sam_renewal_status(record, datetime.now(timezone.utc).date())[1]
        else:
            try:
                existing = vault.load(kind) or {}
            except (OSError, ValueError):
                existing = {}
            client = os.environ.get("NEXUS_DOCUSIGN_CLIENT_ID") or existing.get("client")
            if not client:
                client = ask(label, "Enter the production public integration key registered for Nexus Exchange. Your administrator can supply it. Consent verifies account identity.")
            if not client:
                return
            try:
                url, state, verifier = api.consent(client.strip())
                server = listener(state)
            except (ValueError, OSError):
                feedback.configure(text="Check the integration key and availability of local callback port 54381.")
                return
            def work(stopped):
                with server:
                    code = receive(server, stopped)
                if stopped():
                    raise PermissionError
                record = api.authorize_document(client.strip(), verifier, code)
                if stopped():
                    raise PermissionError
                vault.save(kind, record)
                return "DocuSign confirmed your account. Document sending and signing require separate capabilities."
        def done(message):
            refresh()
            feedback.configure(text=message)
        if submit(work, done):
            feedback.configure(text="Waiting for DocuSign consent in your browser…" if server else "Updating protected account…")
            if server:
                try:
                    opened = open_browser(url)
                except Exception:
                    opened = False
                if not opened:
                    server.denied = True
        elif server:
            server.server_close()

    ttk.Label(parent, text="Accounts", font=("Segoe UI", 14, "bold")).pack(anchor="w")
    ttk.Label(parent, text="Optional connections. Windows protects access on this device.",
              wraplength=480).pack(anchor="w", pady=(2, 3))
    feedback = ttk.Label(parent, wraplength=460, justify="left")
    feedback.pack(anchor="w")
    for kind, label in LABELS.items():
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=(5, 1))
        ttk.Label(row, text=label, font=("Segoe UI", 10, "bold")).pack(side="left")
        actions = ttk.Frame(row)
        actions.pack(side="right")
        if kind == "zoho":
            ttk.Button(actions, text="Set up Zoho", command=setup_zoho).pack(side="left")
            ttk.Button(actions, text="Test Zoho read", command=test_zoho).pack(side="left", padx=3)
        else:
            ttk.Button(actions, text="Connect", command=lambda k=kind: connect(k)).pack(side="left")
        ttk.Button(actions, text="Forget", command=lambda k=kind: forget(k)).pack(side="left", padx=3)
        if kind == "bank":
            ttk.Button(actions, text="Get bank token", command=lambda: open_browser(api.BANK_SIGNUP)).pack(side="left", padx=3)
        statuses[kind] = ttk.Label(parent, wraplength=460)
        statuses[kind].pack(anchor="w")
    refresh()
    return refresh
