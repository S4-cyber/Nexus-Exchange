"""Local candidate handoff from historical SEC research; no new acquisition."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import re
import sqlite3
from tkinter import messagebox, ttk

from .desktop_selection import selection_index
from .atlas_sec_correlation import correlate_sec_metadata
from .atlas_candidate_attachment import bind_candidate_attachment
from .atlas_sec_provider import SecProviderReview
from .ocds_parties import OrganizationQualification, OrganizationReview, CorrelatedSupplier
from .organization_memory import ClaimReceipt
from .corporate_plan_summary import comparison_text, plan_choices
from .corporate_inquiry import render_corporate_inquiry_preview
from .corporate_history_display import history_choices, validate_history_link, same_history_selection

_ERRORS = (OSError, ValueError, TypeError, RecursionError, sqlite3.Error)


def _digest(value):
    return type(value) is str and re.fullmatch('[0-9a-f]{64}', value) is not None


@dataclass(frozen=True, slots=True)
class CandidatePreview:
    receipt: ClaimReceipt
    report: SecProviderReview
    declared_cik: str
    qualification: OrganizationQualification
    declaration_sha256: str
    supplier_keys: tuple[str, ...]
    external_authority: bool = field(default=False, init=False)


def prepare_candidate_preview(receipt, report, declared_cik, qualification, digest):
    """Select only relevant rows from an owner-reviewed, historical declaration."""
    if (type(receipt) is not ClaimReceipt or type(report) is not SecProviderReview
            or type(qualification) is not OrganizationQualification
            or type(qualification.evidence) is not OrganizationReview
            or not _digest(digest) or not _digest(qualification.buyer_key)):
        raise ValueError('ATLAS_CANDIDATE_PREVIEW_INVALID')
    evidence = qualification.evidence
    scope = (receipt.opportunity_key, receipt.manifest_sha256, receipt.observation_sha256)
    if ((report.opportunity_key, report.manifest_sha256, report.observation_sha256) != scope
            or (evidence.opportunity_key, evidence.manifest_sha256, evidence.archive_observation_sha256) != scope):
        raise ValueError('ATLAS_CANDIDATE_SCOPE_CHANGED')
    rows = qualification.suppliers
    if (type(rows) is not tuple or not 1 <= len(rows) <= 100
            or any(type(r) is not CorrelatedSupplier or not _digest(r.organization_key)
                   or r.eligible_for_review is not False for r in rows)
            or len({r.organization_key for r in rows}) != len(rows)):
        raise ValueError('ATLAS_CANDIDATE_PREVIEW_INVALID')
    if report.role == 'buyer' and report.organization_key == qualification.buyer_key:
        keys = tuple(r.organization_key for r in rows)
    elif report.role == 'supplier':
        keys = tuple(r.organization_key for r in rows if r.organization_key == report.organization_key)
    else:
        keys = ()
    if not keys:
        raise ValueError('ATLAS_CANDIDATE_SCOPE_CHANGED')
    return CandidatePreview(receipt, report, declared_cik, qualification, digest, keys)


def confirm_candidate_preview(preview, supplier_key, *, read_qualification,
                              compiled_archive_path, approved=None, halt_check, clock=None):
    """Re-read exact local declarations and then recall the receipt before publication.

    The callback is an owner-controlled reader, not an agent result. No file
    content, paths or approval tokens are persisted. The result is a historical
    annotation, not a durable authorization or current independent assessment.
    """
    def active():
        if approved is not True or halt_check() is not False:
            raise PermissionError('ATLAS_CANDIDATE_DENIED')

    previous = None

    def instant():
        nonlocal previous
        active()
        value = datetime.now(timezone.utc) if clock is None else clock()
        if type(value) is not datetime or value.utcoffset() is None:
            raise ValueError('ATLAS_CANDIDATE_TIME_INVALID')
        value = value.astimezone(timezone.utc)
        if previous is not None and value < previous:
            raise ValueError('ATLAS_CANDIDATE_CLOCK_REGRESSION')
        previous = value
        return value

    active()
    if (type(preview) is not CandidatePreview or preview != prepare_candidate_preview(
            preview.receipt, preview.report, preview.declared_cik,
            preview.qualification, preview.declaration_sha256)
            or supplier_key not in preview.supplier_keys):
        raise ValueError('ATLAS_CANDIDATE_PREVIEW_INVALID')
    instant()
    qualification, digest = read_qualification(clock=instant, halt_check=halt_check)
    active()
    fresh = prepare_candidate_preview(preview.receipt, preview.report, preview.declared_cik,
                                      qualification, digest)
    if fresh != preview:
        raise ValueError('ATLAS_CANDIDATE_DECLARATION_CHANGED')
    correlation = correlate_sec_metadata(compiled_archive_path=compiled_archive_path,
        selected_receipt=preview.receipt, qualification=qualification, supplier_key=supplier_key,
        report=preview.report, declared_cik=preview.declared_cik, approved=True,
        halt_check=halt_check, clock=instant)
    active()
    attachment = bind_candidate_attachment(qualification=qualification,
        declaration_sha256=digest, supplier_key=supplier_key, report=preview.report,
        correlation=correlation)
    active()
    return attachment


def candidate_text(attachment):
    result = attachment.correlation
    return '\n'.join((
        'HISTORICAL CORPORATE CANDIDATE — ALL COMMERCIAL ACTIONS HELD',
        'Evidence namespace: ' + attachment.scope_kind,
        'Declaration SHA-256: ' + attachment.declaration_sha256,
        'Release key: ' + attachment.release_key,
        'Opportunity key: ' + result.metadata.opportunity_key,
        'Manifest SHA-256: ' + result.metadata.manifest_sha256,
        'Saved observation SHA-256: ' + result.metadata.observation_sha256,
        'Buyer key: ' + result.buyer_key, 'Supplier key: ' + result.supplier_key,
        'Metadata organization: ' + result.metadata.organization_key,
        'Claimed role: ' + result.metadata.role,
        'Source endpoint: ' + result.metadata.source_url,
        'Response SHA-256: ' + result.metadata.response_sha256,
        'Retrieved UTC: ' + result.metadata.retrieved_at.isoformat(),
        'No independent identity, capacity, contact permission or authority.',
        'Hold reasons:', *result.holds))


class SecCandidateControls:
    """Transient inline selection after one completed provider report."""
    context: tuple[ClaimReceipt, SecProviderReview, str] | None
    preview: CandidatePreview | None
    paths: tuple[str, str] | None

    def __init__(self, parent, *, window, status, write_details, blocked, scope_current,
                 select_file, read_qualification, compiled_archive_path, confirm=None,
                 council_review=None, council_plans=None, council_inquiry=None,
                 history_discovery=None, history_review=None):
        self.window, self.status, self.write_details = window, status, write_details
        self.blocked, self.scope_current = blocked, scope_current
        self.select_file, self.read_qualification = select_file, read_qualification
        self.archive = compiled_archive_path
        self.confirm = messagebox.askyesno if confirm is None else confirm
        self.frame = ttk.Frame(parent)
        candidate_row = ttk.Frame(self.frame)
        candidate_row.pack(fill='x')
        self.load_button = ttk.Button(candidate_row, text='Load corporate candidate files', command=self.load)
        self.load_button.pack(side='left')
        self.selector = ttk.Combobox(candidate_row, state='readonly', width=35)
        self.selector.pack(side='left', padx=5, fill='x', expand=True)
        self.attach_button = ttk.Button(candidate_row, text='Attach selected metadata', command=self.attach)
        self.attach_button.pack(side='left')
        self.council_review = council_review
        self.council_plans = council_plans
        self.council_inquiry = council_inquiry
        self.inquiry_button = None
        self.history_discovery, self.history_review = history_discovery, history_review
        self.history_find_button = self.history_entry = self.history_review_button = None
        self.plan_entry = self.council_button = self.plan_find_button = None
        if council_review is not None and council_plans is not None:
            plan_row = ttk.Frame(self.frame)
            plan_row.pack(fill='x', pady=(4, 0))
            self.plan_find_button = ttk.Button(plan_row, text='Find saved Council plans',
                                               command=self.discover_plans)
            self.plan_find_button.pack(side='left')
            self.plan_entry = ttk.Combobox(plan_row, state='readonly', width=35)
            self.plan_entry.pack(side='left', padx=5, fill='x', expand=True)
            self.council_button = ttk.Button(plan_row, text='Review selected plan',
                                             command=self.attach_council)
            self.council_button.pack(side='left')
            if council_inquiry is not None:
                inquiry_row = ttk.Frame(self.frame)
                inquiry_row.pack(fill='x', pady=(4, 0))
                self.inquiry_button = ttk.Button(inquiry_row, text='Preview draft inquiry',
                                                 command=self.draft_inquiry)
                self.inquiry_button.pack(side='left')
        if self.plan_entry is not None and history_discovery is not None and history_review is not None:
            history_row = ttk.Frame(self.frame)
            history_row.pack(fill='x', pady=(4, 0))
            self.history_find_button = ttk.Button(history_row, text='Find local correspondence',
                                                  command=self.discover_correspondence)
            self.history_find_button.pack(side='left')
            self.history_entry = ttk.Combobox(history_row, state='disabled', width=35)
            self.history_entry.pack(side='left', padx=5, fill='x', expand=True)
            self.history_review_button = ttk.Button(history_row, text='Review selected thread',
                                                    command=self.review_correspondence)
            self.history_review_button.pack(side='left')
            self.plan_entry.bind('<<ComboboxSelected>>', self._history_plan_changed)
        self.clear()
        self.selector.bind('<<ComboboxSelected>>', self._supplier_changed)

    def _supplier_changed(self, _event=None):
        if self.plan_supplier_key is not None and self.selector.get() != self.plan_supplier_key:
            self._clear_plans()
            self.write_details('Supplier changed. Discover saved plans again.')
            self.status.configure(text='Saved plan comparison cleared; supplier changed.')

    def clear(self):
        self.generation = object()
        self.context = self.preview = self.paths = None
        self.running = False
        self.load_button.state(('disabled',))
        self.selector.set('')
        self.selector.configure(values=())
        self.attach_button.state(('disabled',))
        self._clear_plans()
        if self.plan_find_button is not None:
            self.plan_find_button.state(('disabled',))

    def _clear_plans(self):
        self._clear_history()
        if self.history_find_button is not None:
            self.history_find_button.state(('disabled',))
        self.plan_ids = self.plan_labels = ()
        self.plan_supplier_key = None
        if self.plan_entry is not None:
            self.plan_entry.set('')
            self.plan_entry.configure(values=(), state='disabled')
        if self.council_button is not None:
            self.council_button.state(('disabled',))
        if self.inquiry_button is not None:
            self.inquiry_button.state(('disabled',))

    def set_report(self, receipt, report, cik):
        self.clear()
        self.context = (receipt, report, cik)
        self.load_button.state(('!disabled',))

    def _active_candidate(self) -> tuple[
        object, tuple[ClaimReceipt, SecProviderReview, str], CandidatePreview, tuple[str, str]
    ] | None:
        # No callback may use an incomplete or already invalidated selection.
        if self.running or self.context is None or self.preview is None or self.paths is None:
            return None
        return self.generation, self.context, self.preview, self.paths

    def current(self, token, context):
        if context is None:
            return False
        receipt, _, _ = context
        return (self.window.winfo_exists() and self.frame.winfo_exists()
                and token is self.generation and self.context is context
                and self.blocked() is False and self.scope_current(receipt) is True)

    def _finish(self, token, message, text=''):
        if self.window.winfo_exists() and token is self.generation:
            self.clear()
            self.status.configure(text=message)
            self.write_details(text)

    def load(self):
        if self.running or self.context is None:
            return
        token, context = self.generation, self.context
        self.running = True
        self.preview = self.paths = None
        self.selector.set('')
        self.selector.configure(values=())
        self.attach_button.state(('disabled',))
        self._clear_plans()
        if self.plan_find_button is not None:
            self.plan_find_button.state(('disabled',))
        def current():
            return self.current(token, context)
        try:
            if not current():
                raise ValueError('ATLAS_CANDIDATE_SCOPE_CHANGED')
            compiled = self.select_file(parent=self.window, filetypes=[('Compiled procurement manifest', '*.json')])
            if not compiled or not current():
                raise ValueError('ATLAS_CANDIDATE_CANCELLED')
            declarations = self.select_file(parent=self.window, filetypes=[('Atlas compiled declarations', '*.json')])
            if not declarations or not current():
                raise ValueError('ATLAS_CANDIDATE_CANCELLED')
            qualification, digest = self.read_qualification(compiled, declarations, halt_check=lambda: not current())
            receipt, report, cik = context
            preview = prepare_candidate_preview(receipt, report, cik, qualification, digest)
            if not current():
                raise ValueError('ATLAS_CANDIDATE_SCOPE_CHANGED')
            self.preview, self.paths = preview, (compiled, declarations)
            self.selector.configure(values=preview.supplier_keys)
            self.selector.current(0)
            self.attach_button.state(('!disabled',))
            if self.plan_find_button is not None:
                self.plan_find_button.state(('!disabled',))
            self.status.configure(text='Select one historical supplier key. All candidates remain held.')
            self.write_details('\n'.join(('HISTORICAL CANDIDATE PREVIEW — NO AUTHORITY',
                'Declaration SHA-256: ' + digest, 'Buyer key: ' + qualification.buyer_key,
                'Metadata organization: ' + preview.report.organization_key,
                'Response SHA-256: ' + preview.report.response_sha256,
                'Eligible for local correlation only:', *preview.supplier_keys)))
        except _ERRORS:
            self._finish(token, 'Corporate candidate files cancelled, rejected or scope changed. Recall again.')
        finally:
            if token is self.generation:
                self.running = False

    def attach(self):
        active = self._active_candidate()
        if active is None:
            return
        token, context, preview, paths = active
        key = self.selector.get()
        self.running = True
        def current():
            return (self.current(token, context) and self.preview is preview
                    and self.selector.get() == key and key in preview.supplier_keys)
        try:
            if not current():
                raise ValueError('ATLAS_CANDIDATE_SCOPE_CHANGED')
            approved = self.confirm('Attach historical corporate metadata',
                'Re-read both selected local files and attach historical metadata only? '
                'No network, storage or commercial permission.\n\n'
                'Opportunity key: ' + preview.receipt.opportunity_key + '\nDeclaration SHA-256: '
                + preview.declaration_sha256 + '\nBuyer key: ' + preview.qualification.buyer_key
                + '\nSupplier key: ' + key + '\nResponse SHA-256: ' + preview.report.response_sha256,
                parent=self.window.winfo_toplevel(), default=messagebox.NO)
            if approved is not True or not current():
                raise ValueError('ATLAS_CANDIDATE_CANCELLED')
            result = confirm_candidate_preview(preview, key,
                read_qualification=lambda **kw: self.read_qualification(*paths, **kw),
                compiled_archive_path=self.archive, approved=True, halt_check=lambda: not current())
            if not current():
                raise ValueError('ATLAS_CANDIDATE_SCOPE_CHANGED')
            self._finish(token, 'Historical metadata attached locally. All commercial actions held.',
                         candidate_text(result))
        except _ERRORS:
            self._finish(token, 'Corporate candidate attachment cancelled, rejected or scope changed. Recall again.')
        finally:
            if token is self.generation:
                self.running = False

    def discover_plans(self):
        """Read the bounded local list only with explicit, generation-bound consent."""
        active = self._active_candidate()
        if (active is None or self.plan_find_button is None
                or self.plan_entry is None or self.council_button is None):
            return
        token, context, preview, paths = active
        key = self.selector.get()
        self._clear_plans()
        self.running = True

        def current():
            return (self.current(token, context) and self.preview is preview
                    and self.paths is paths and self.selector.get() == key
                    and key in preview.supplier_keys)

        try:
            if not current():
                raise ValueError('ATLAS_CANDIDATE_SCOPE_CHANGED')
            self.write_details('Saved plan comparison cleared. Awaiting local discovery.')
            approved = self.confirm('Find saved Council plans',
                'Read the local saved plans for this exact procurement and current owner profile? '
                'No network, new records, scoring change or commercial permission.\n\n'
                'Opportunity key: ' + preview.receipt.opportunity_key
                + '\nManifest SHA-256: ' + preview.receipt.manifest_sha256,
                parent=self.window.winfo_toplevel(), default=messagebox.NO)
            if approved is not True or not current():
                raise ValueError('ATLAS_CANDIDATE_CANCELLED')
            summaries = self.council_plans(preview=preview, compiled_path=paths[0], confirmed=True)
            ids, labels = plan_choices(summaries)
            comparison = comparison_text(summaries)
            if not current():
                raise ValueError('ATLAS_CANDIDATE_PLAN_LIST_INVALID')
            self.plan_ids, self.plan_labels = ids, labels
            self.plan_supplier_key = key
            self.write_details('Historical supplier key: ' + key + '\n' + comparison)
            if ids:
                self.plan_entry.configure(values=labels, state='readonly')
                self.council_button.state(('!disabled',))
                if self.inquiry_button is not None:
                    self.inquiry_button.state(('!disabled',))
                if self.history_find_button is not None:
                    self.history_find_button.state(('!disabled',))
                self.status.configure(text='Select a saved plan; displayed terms are historical assumptions. All actions held.')
            else:
                self.status.configure(text='No saved Council plans for this exact current scope.')
        except _ERRORS:
            if self.window.winfo_exists() and token is self.generation:
                self._clear_plans()
                self.write_details('No current saved plan comparison.')
                self.status.configure(text='Saved plan discovery cancelled, rejected or scope changed.')
        finally:
            if token is self.generation:
                self.running = False

    def _selected_plan_id(self):
        if self.plan_entry is None:
            return None
        index = selection_index(self.plan_entry)
        if (0 <= index < len(self.plan_ids) and index < len(self.plan_labels)
                and self.plan_entry.get() == self.plan_labels[index]
                and self.selector.get() == self.plan_supplier_key):
            return self.plan_ids[index]
        return None

    def attach_council(self):
        """Consume an explicit saved-plan selection through the trusted owner runtime."""
        self._review_selected_plan(inquiry=False)

    def draft_inquiry(self):
        """Preview a recipient-free inquiry through the same scoped selection."""
        if self.inquiry_button is not None:
            self._review_selected_plan(inquiry=True)

    def _review_selected_plan(self, *, inquiry):
        active = self._active_candidate()
        if active is None or self.plan_entry is None:
            return
        token, context, preview, paths = active
        key, plan_id = self.selector.get(), self._selected_plan_id()
        ids, labels = self.plan_ids, self.plan_labels
        if not _digest(plan_id) or plan_id not in ids:
            self.status.configure(text='Select a plan from the current scoped discovery list.')
            return
        self.running = True

        def current():
            return (self.current(token, context) and self.preview is preview
                    and self.paths is paths and self.selector.get() == key
                    and key in preview.supplier_keys and self.plan_ids is ids
                    and self.plan_labels is labels and plan_id in ids
                    and self._selected_plan_id() == plan_id)

        try:
            if not current():
                raise ValueError('ATLAS_CANDIDATE_SCOPE_CHANGED')
            title = 'Preview draft inquiry' if inquiry else 'Review saved Council plan'
            prompt = ('Re-read both local files and the exact saved Council plan to preview a '
                      'recipient-free, nonbinding local inquiry? No sending, storage or authority.\n\n'
                      if inquiry else
                      'Re-read both local files and the exact saved Council plan? Historical context only; '
                      'no network, storage, scoring change or commercial permission.\n\n')
            approved = self.confirm(title, prompt
                + 'Plan ID: ' + plan_id + '\nSupplier key: ' + key
                + '\nDeclaration SHA-256: ' + preview.declaration_sha256
                + '\nResponse SHA-256: ' + preview.report.response_sha256,
                parent=self.window.winfo_toplevel(), default=messagebox.NO)
            if approved is not True or not current():
                raise ValueError('ATLAS_CANDIDATE_CANCELLED')
            callback = self.council_inquiry if inquiry else self.council_review
            result = callback(plan_id, preview=preview, supplier_key=key,
                compiled_path=paths[0], declaration_path=paths[1], confirmed=True)
            if not current():
                raise ValueError('ATLAS_CANDIDATE_SCOPE_CHANGED')
            if inquiry:
                body = render_corporate_inquiry_preview(result, plan_id=plan_id, supplier_key=key)
                if not current():
                    raise ValueError('ATLAS_CANDIDATE_SCOPE_CHANGED')
                self._finish(token, 'Local inquiry preview only. Recipient unverified; all actions held.', body)
            else:
                self._finish(token, 'Saved Council plan reviewed locally. All commercial actions held.',
                    'HISTORICAL CORPORATE CONTEXT — NOT A CURRENT DECISION\n'
                    + json.dumps(result, ensure_ascii=True, indent=2, sort_keys=True))
        except _ERRORS:
            message = ('Inquiry preview cancelled, rejected or scope changed. Recall again.' if inquiry else
                       'Council corporate context cancelled, rejected or scope changed. Recall again.')
            self._finish(token, message)
        finally:
            if token is self.generation:
                self.running = False

    def _clear_history(self):
        self.history_rows = self.history_labels = ()
        self.history_plan_id = None
        if self.history_entry is not None:
            self.history_entry.set('')
            self.history_entry.configure(values=(), state='disabled')
        if self.history_review_button is not None:
            self.history_review_button.state(('disabled',))

    def _history_plan_changed(self, _event=None):
        if self.history_plan_id is not None and self._selected_plan_id() != self.history_plan_id:
            self._clear_history()
            self.write_details('Plan changed. Discover correspondence again.')
            self.status.configure(text='Correspondence selection cleared; plan changed.')

    def _selected_history(self):
        if self.history_entry is None:
            return None
        index = selection_index(self.history_entry)
        if (self._selected_plan_id() == self.history_plan_id
                and 0 <= index < len(self.history_rows)
                and self.history_entry.get() == self.history_labels[index]):
            return self.history_rows[index]
        return None

    def discover_correspondence(self):
        self._correspondence(review=False)

    def review_correspondence(self):
        self._correspondence(review=True)

    def _correspondence(self, *, review):
        active = self._active_candidate()
        if active is None or self.history_entry is None or self.history_review_button is None:
            return
        token, context, preview, paths = active
        key, plan_id = self.selector.get(), self._selected_plan_id()
        ids, labels = self.plan_ids, self.plan_labels
        selected = self._selected_history() if review else None
        if not review:
            self._clear_history()
            self.write_details('Correspondence selection cleared. Awaiting local discovery.')
        if not _digest(plan_id) or plan_id not in ids or (review and selected is None):
            self.status.configure(text='Select a current saved plan and, for review, a discovered thread.')
            return
        history_rows = self.history_rows
        self.running = True

        def current():
            return (self.current(token, context) and self.preview is preview and self.paths is paths
                    and self.selector.get() == key and key in preview.supplier_keys
                    and self.plan_ids is ids and self.plan_labels is labels
                    and self._selected_plan_id() == plan_id and self.history_rows is history_rows
                    and (not review or self._selected_history() is selected))

        try:
            if not current():
                raise ValueError('ATLAS_CORRESPONDENCE_SCOPE_CHANGED')
            approved = self.confirm('Review local correspondence' if review else 'Find local correspondence',
                'Read existing local quotation request, recipient and thread records for this exact plan? '
                'Historical only; no contact authentication, new records, sending or authority.\n\n'
                + 'Plan ID: ' + plan_id + '\nSupplier key: ' + key
                + ('\nDraft ID: ' + selected['draft_id'] + '\nRecipient ID: ' + selected['recipient_id']
                   if selected is not None else ''), parent=self.window.winfo_toplevel(), default=messagebox.NO)
            if approved is not True or not current():
                raise ValueError('ATLAS_CORRESPONDENCE_CANCELLED')
            args = dict(preview=preview, supplier_key=key, compiled_path=paths[0],
                        declaration_path=paths[1], confirmed=True)
            if selected is not None:
                result = self.history_review(plan_id, draft_id=selected['draft_id'],
                                             recipient_id=selected['recipient_id'], **args)
                result = validate_history_link(result, plan_id=plan_id, supplier_key=key)
                if not current() or not same_history_selection(selected, result,
                        plan_id=plan_id, supplier_key=key):
                    raise ValueError('ATLAS_CORRESPONDENCE_CHANGED')
                from .corporate_history_display import render_history_events
                self._finish(token, 'Local historical thread reviewed; recipient unverified. All actions held.',
                    render_history_events(result, plan_id=plan_id, supplier_key=key))
            else:
                rows, choices = history_choices(self.history_discovery(plan_id, **args),
                                                plan_id=plan_id, supplier_key=key)
                if not current():
                    raise ValueError('ATLAS_CORRESPONDENCE_SCOPE_CHANGED')
                self.history_rows, self.history_labels, self.history_plan_id = rows, choices, plan_id
                if rows:
                    self.history_entry.configure(values=choices, state='readonly')
                    self.history_review_button.state(('!disabled',))
                self.write_details('HISTORICAL LOCAL CORRESPONDENCE — ALL ACTIONS HELD\n'
                    + ('\n'.join(choices) if choices else 'No matching retained threads.'))
                self.status.configure(text='Select a retained thread for independent local revalidation.'
                                      if choices else 'No matching retained threads in this scope.')
        except _ERRORS:
            if self.window.winfo_exists() and token is self.generation:
                self._clear_history()
                self.write_details('No current correspondence selection.')
                self.status.configure(text='Correspondence review cancelled, rejected or scope changed. Discover again.')
        finally:
            if token is self.generation:
                self.running = False
