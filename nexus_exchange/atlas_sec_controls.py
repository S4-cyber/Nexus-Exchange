"""Transient native review of one explicitly recalled local organization claim."""
import re
import sqlite3
from tkinter import messagebox, ttk


_ERRORS = (OSError, ValueError, TypeError, RecursionError, sqlite3.Error)
SCHEME = 'NEXUS-SEC-CIK'


def sec_review_text(result):
    return '\n'.join((
        'HISTORICAL LOCAL CORPORATE EVIDENCE — NO INDEPENDENT VERIFICATION OR AUTHORITY',
        'Local JSON only; no authenticated retrieval, legal identity or eligibility clearance.',
        'Opportunity key: ' + result.opportunity_key,
        'Manifest SHA-256: ' + result.manifest_sha256,
        'Saved observation SHA-256: ' + result.observation_sha256,
        'Organization key: ' + result.organization_key,
        'Claimed role: ' + result.role,
        'Expected endpoint (not retrieved): ' + result.source_url,
        'Local response SHA-256: ' + result.response_sha256,
        'Evaluated UTC: ' + result.evaluated_at.isoformat(),
        '', 'All candidates remain held.', 'Hold reasons:', *result.holds))


class SecEvidenceControls:
    def __init__(self, parent, *, window, status, write_details, blocked,
                 scope_current, select_file, review, confirm=None):
        self.window = window
        self.status = status
        self.write_details = write_details
        self.blocked = blocked
        self.scope_current = scope_current
        self.select_file = select_file
        self.review = review
        self.confirm = messagebox.askyesno if confirm is None else confirm
        self.frame = ttk.Frame(parent)
        ttk.Label(self.frame, text='Recalled SEC claim').pack(side='left')
        self.selector = ttk.Combobox(self.frame, state='readonly', width=30)
        self.selector.pack(side='left', padx=5, fill='x', expand=True)
        self.selector.bind('<<ComboboxSelected>>', self.show_selection)
        ttk.Label(self.frame, text='Original CIK').pack(side='left')
        self.cik = ttk.Entry(self.frame, width=12)
        self.cik.pack(side='left', padx=5)
        self.review_button = ttk.Button(self.frame, text='Review local SEC JSON', command=self.run)
        self.review_button.pack(side='left')
        self.clear()
        window.bind('<Unmap>', self.hidden, add='+')

    def alive(self):
        return self.window.winfo_exists() and self.frame.winfo_exists()

    def clear(self):
        self.generation = object()
        self.receipt = None
        self.claims = ()
        self.displayed = None
        self.running = False
        self.has_report = False
        self.selector.set('')
        self.selector.configure(values=())
        self.cik.state(('!disabled',))
        self.cik.delete(0, 'end')
        self.cik.state(('disabled',))
        self.review_button.state(('disabled',))

    def invalidate(self):
        if self.alive() and (self.receipt is not None or self.has_report or self.running):
            self.clear()
            self.write_details('')
            self.status.configure(text='Corporate evidence selection cleared. Recall a receipt to review again.')

    def hidden(self, event):
        if event.widget is self.window:
            self.invalidate()

    def set_receipt(self, receipt):
        self.clear()
        if receipt is None or self.blocked() is not False or self.scope_current(receipt) is not True:
            return
        self.claims = tuple(c for c in receipt.claims if c[1] == SCHEME)
        if not self.claims:
            return
        self.receipt = receipt
        self.selector.configure(values=tuple(f'{i+1}: {c[2]} / {c[0][:16]}'
                                             for i, c in enumerate(self.claims)))

    def selected(self):
        i = self.selector.current()
        return self.claims[i] if 0 <= i < len(self.claims) else None

    def show_selection(self, _event=None):
        if self.receipt is None:
            return
        if self.blocked() is not False or self.scope_current(self.receipt) is not True:
            self.invalidate()
            return
        self.generation = object()
        self.running = False
        self.displayed = self.selected()
        self.cik.state(('!disabled',))
        self.cik.delete(0, 'end')
        if self.displayed is None:
            self.cik.state(('disabled',))
            self.review_button.state(('disabled',))
            self.write_details('')
            return
        key, scheme, role = self.displayed
        self.write_details('\n'.join((
            'HISTORICAL CLAIM ONLY — NO INDEPENDENT VERIFICATION OR AUTHORITY',
            'Opportunity key: ' + self.receipt.opportunity_key,
            'Manifest SHA-256: ' + self.receipt.manifest_sha256,
            'Saved observation SHA-256: ' + self.receipt.observation_sha256,
            'Organization: ' + role + ' / ' + scheme + ' / ' + key,
            'Enter the original declared CIK spelling and choose a local SEC JSON file.')))
        self.status.configure(text='Selected historical SEC claim. Explicit confirmation required.')
        self.review_button.state(('!disabled',))

    def run(self):
        if self.running:
            return
        receipt, claim, cik = self.receipt, self.selected(), self.cik.get()
        if receipt is None or claim is None or claim != self.displayed:
            self.status.configure(text='Recall a receipt and select an exact SEC claim first.')
            return
        if self.blocked() is not False or self.scope_current(receipt) is not True:
            self.invalidate()
            return
        if not re.fullmatch('[0-9]{1,10}', cik) or int(cik) == 0:
            self.status.configure(text='Enter the original positive CIK (1–10 ASCII digits).')
            return
        token = self.generation
        self.running = True
        self.review_button.state(('disabled',))
        self.write_details('')

        def current():
            return (self.alive() and token is self.generation and self.receipt is receipt
                    and self.selected() == claim and self.cik.get() == cik
                    and self.blocked() is False and self.scope_current(receipt) is True)

        def finish(message, result=None):
            if not self.alive() or token is not self.generation:
                return
            self.clear()
            self.status.configure(text=message)
            self.write_details('' if result is None else sec_review_text(result))
            self.has_report = result is not None

        try:
            path = self.select_file(parent=self.window, filetypes=[('Local SEC submissions JSON', '*.json')])
            if not current() or not path:
                finish('Corporate evidence review cancelled or scope changed.')
                return
            approved = self.confirm('Review one local SEC evidence file',
                'Compare this local file only? No network request, storage or commercial authority.\n\n'
                'Opportunity key: ' + receipt.opportunity_key + '\nManifest SHA-256: ' + receipt.manifest_sha256
                + '\nSaved observation SHA-256: ' + receipt.observation_sha256
                + '\nOrganization key: ' + claim[0] + '\nOriginal CIK: ' + cik,
                parent=self.window.winfo_toplevel(), default=messagebox.NO)
            if not current() or approved is not True:
                finish('Corporate evidence review declined or scope changed.')
                return
            result = self.review(path, selected_receipt=receipt, organization_key=claim[0],
                                 declared_cik=cik, approved=True, halt_check=lambda: not current())
            if not current():
                finish('Corporate evidence scope changed. No report displayed.')
                return
            finish('Historical local corporate comparison only. All candidates remain held.', result)
        except _ERRORS:
            finish('Corporate evidence review rejected or unavailable. Recall and select again.')
