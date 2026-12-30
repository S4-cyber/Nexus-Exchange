"""Fixed-scope native local correspondence. No external delivery."""
import sqlite3
from .desktop_selection import selection_index
from .operator_drafts import _shape, _stored_stamp
from .operator_recipients import _scope, _for_draft, _FLAGS_EXTRA, render_correspondence
from .correspondence_thread import validate_thread, MAX_EVENTS, _KINDS
from .evidence import EvidenceError, fingerprint, parse_reference
from .operator_workspace import SUPPLIER_FIELDS, parse_supplier
from .followup_export import write_reviewed_text
from .diplomat_followup import render_followup
from .thread_overview import ThreadOverview, thread_values


def _recipient_history_review(candidate, history):
    """Summarize already validated same-draft declarations; never verify a mailbox."""
    fields=('organization_name','email','source_url')
    current=tuple(candidate['recipient'][key] for key in fields)
    ids=[]; conflicts=[]
    for record in history['rows']:
        previous=record['candidate']
        key=previous['recipient_id']
        ids.append(key)
        if tuple(previous['recipient'][field] for field in fields)!=current:
            conflicts.append(key)
    return dict(candidate_id=candidate['recipient_id'],history_ids=tuple(ids),
                conflicting_ids=tuple(conflicts),truncated=history['truncated'])


def preview_followup_snapshot(draft, candidate, current):
    """Canonical historical preview from a fresh exact local snapshot."""
    scope=_scope(draft)
    candidate=_for_draft(draft,candidate)
    if current is not None:
        current=validate_thread(draft,candidate,current,halted=False)
    if current is None:
        raise ValueError('saved local thread required')
    reply=next((event for event in reversed(current['events'])
                if event['kind']=='SIMULATED_REPLY'),None)
    if reply is None:
        raise ValueError('simulated reply evidence required')
    if any(event['kind']=='LOCAL_FOLLOWUP_DRAFT' and event['sequence']>reply['sequence']
           for event in current['events']):
        raise ValueError('a local follow-up is already recorded after this simulated reply')
    body='\n'.join((
        'LOCAL FOLLOW-UP DRAFT — DO NOT SEND',
        'Declared role mailbox (unverified): '+candidate['recipient']['email'],
        'Subject: Request for clarification (nonbinding draft)',
        '',
        'Reference: '+scope['draft_id'],
        'Please clarify current availability, indicative pricing, delivery timing,',
        'applicable requirements and any limitations for the referenced request.',
        'Any information would be for evaluation only. No order, acceptance,',
        'payment, agreement or authority to proceed is conveyed by this draft.',
        '',
        'Local context only: simulated reply evidence exists; its content was not read.',
        'No external message, recipient identity or permission to contact is verified.'))
    return dict(draft_id=scope['draft_id'],recipient_id=candidate['recipient_id'],
                thread_id=current['thread_id'],head=current['head_sha256'],
                reply_event_sha256=reply['event_sha256'],
                evidence_reference=reply['evidence_reference'],body=body,
                historical_only=True,**dict.fromkeys(_FLAGS_EXTRA,False))


def correspondence_for_selection(workspace, draft, fields):
    """An entirely blank Operator form permits saved history inspection only."""
    if (type(fields) is dict and set(fields) == {key for key, _ in SUPPLIER_FIELDS}
            and all(type(value) is str and value == '' for value in fields.values())):
        return SavedRecipientHistory(workspace, draft)
    return CorrespondenceWorkspace(workspace, draft, fields)


class SavedRecipientHistory:
    history_only = True

    def __init__(self, workspace, draft):
        self.workspace = workspace
        self.draft = workspace._draft(draft)
        self.scope = _scope(self.draft)

    def _call(self, operation, **inputs):
        if self.history_only and operation not in ('recipient_history', 'recipient_evidence', 'thread_history', 'thread_evidence', 'thread_scout'):
            raise PermissionError('saved correspondence is read-only')
        self.workspace._permit()
        result=self.workspace.action(operation,self.workspace.plan_id,
                                     draft_id=self.scope['draft_id'],**inputs)
        self.workspace._permit()
        if operation=='thread_history' and result is None:
            return None
        if type(result) is not dict or any(result.get(k) is not False for k in _FLAGS_EXTRA):
            raise ValueError('correspondence authority mismatch')
        return result

    def _record(self,record):
        _shape(record,{'version','candidate','recorded_at','state','historical_only',*_FLAGS_EXTRA})
        if (type(record['version']) is not int or record['version']!=1 or
                record['state']!='DECLARED_RECIPIENT_DRAFT_ONLY' or
                record['historical_only'] is not True or
                any(record[k] is not False for k in _FLAGS_EXTRA)):
            raise ValueError('invalid recipient history')
        _stored_stamp(record['recorded_at'])
        _for_draft(self.draft,record['candidate'])
        return record

    def history(self):
        result=self._call('recipient_history',limit=100)
        if (result.get('scope')!=self.scope or result.get('historical_only') is not True or
                type(result.get('rows')) is not list or len(result['rows'])>100 or
                type(result.get('truncated')) is not bool):
            raise ValueError('invalid recipient history')
        keys=[self._record(row)['candidate']['recipient_id'] for row in result['rows']]
        if len(set(keys))!=len(keys):
            raise ValueError('duplicate recipient history')
        return result

    def compare_evidence(self, record, path):
        """Check the user's selected file against this exact historical declaration."""
        self.workspace._permit()
        candidate = self._record(record)['candidate']
        result = self._call('recipient_evidence', recipient_id=candidate['recipient_id'],
                            evidence_path=path, confirmed=True)
        _shape(result, {'status', 'byte_match', 'expected_reference', 'observed_reference',
                        'historical_only', 'execution_eligible', 'draft_id', 'recipient_id',
                        *_FLAGS_EXTRA})
        parse_reference(result['observed_reference'])
        expected = candidate['evidence_reference']
        same = result['observed_reference'] == expected
        if (result['recipient_id'] != candidate['recipient_id']
                or result['draft_id'] != self.scope['draft_id']
                or result['expected_reference'] != expected
                or result['historical_only'] is not True or result['execution_eligible'] is not False
                or result['byte_match'] is not same
                or result['status'] != ('BYTE_MATCH' if same else 'BYTE_MISMATCH')):
            raise ValueError('inconsistent recipient evidence comparison')
        self.workspace._permit()
        return result

    def _selected_event(self, record, thread, event_sha256):
        from .operator_drafts import _hash
        self.workspace._permit()
        candidate = self._record(record)['candidate']
        current = validate_thread(self.draft, candidate, thread, halted=False)
        _hash(event_sha256)
        event = next((e for e in current['events'] if e['event_sha256'] == event_sha256), None)
        if event is None:
            raise ValueError('select a saved thread event')
        return candidate, current, event

    def event_scout_text(self, record, thread, event_sha256):
        """Only fingerprints and local guidance, never a saved mailbox or reply body."""
        from .correspondence_thread import _FLAGS
        from .council_scout import evidence_text
        from .operator_scenarios import validate_draft_evidence

        candidate, current, event = self._selected_event(record, thread, event_sha256)
        report = self._call('thread_scout', recipient_id=current['recipient_id'],
                            expected_head=current['head_sha256'], event_sha256=event_sha256)
        pins = {k: current[k] for k in ('draft_id', 'recipient_id', 'thread_id', 'head_sha256')}
        pins.update(event_sha256=event_sha256, event_reference=event['evidence_reference'],
                    recipient_reference=candidate['evidence_reference'])
        _shape(report, {*pins, *_FLAGS, 'draft_review', 'historical_only', 'execution_eligible'})
        if (any(report[k] != value for k, value in pins.items())
                or report['historical_only'] is not True or report['execution_eligible'] is not False
                or any(report[k] is not False for k in _FLAGS)):
            raise ValueError('correspondence source review mismatch')
        review = validate_draft_evidence(self.draft, report['draft_review'])
        text = evidence_text(review['evidence'])
        self.workspace._permit()
        return '\n'.join([
            f"Saved event {event['sequence']} · {event['kind']} · {event['recorded_at']}",
            'Recipient and reply unverified. No file checked or message sent.',
            text, '', 'Quotation draft: ' + pins['draft_id'],
            'Recipient: ' + pins['recipient_id'], 'Declaration evidence: ' + pins['recipient_reference'],
            'Thread: ' + pins['thread_id'], 'Head: ' + pins['head_sha256'],
            'Event: ' + event_sha256, 'Event evidence: ' + pins['event_reference'],
        ])

    def compare_event(self, record, thread, event_sha256, path):
        """Compare a selected file to one previously inspected local event."""
        from .correspondence_thread import _FLAGS
        _, current, event = self._selected_event(record, thread, event_sha256)
        result = self._call('thread_evidence', recipient_id=current['recipient_id'],
                            expected_head=current['head_sha256'], event_sha256=event_sha256,
                            evidence_path=path, confirmed=True)
        _shape(result, {'status', 'byte_match', 'expected_reference', 'observed_reference',
                        'historical_only', 'execution_eligible', 'draft_id', 'recipient_id',
                        'thread_id', 'head_sha256', 'event_sha256', *_FLAGS})
        parse_reference(result['observed_reference'])
        expected = event['evidence_reference']
        same = result['observed_reference'] == expected
        if (any(result[k] != current[k] for k in ('draft_id', 'recipient_id', 'thread_id', 'head_sha256'))
                or result['event_sha256'] != event_sha256 or result['expected_reference'] != expected
                or result['historical_only'] is not True or result['execution_eligible'] is not False
                or any(result[k] is not False for k in _FLAGS) or result['byte_match'] is not same
                or result['status'] != ('BYTE_MATCH' if same else 'BYTE_MISMATCH')):
            raise ValueError('inconsistent event evidence comparison')
        self.workspace._permit()
        return result

    def thread(self,record,*,create=False,confirmed=None):
        self.workspace._permit()
        candidate=self._record(record)['candidate']
        if type(create) is not bool:
            raise ValueError('invalid thread operation')
        if create:
            if self.history_only or not isinstance(self, CorrespondenceWorkspace) or confirmed is not True:
                raise PermissionError('explicit local thread confirmation required')
            result=self._call('thread_open',recipient_id=candidate['recipient_id'],
                              supplier=self.supplier,confirmed=True)
        else:
            result=self._call('thread_history',recipient_id=candidate['recipient_id'])
        if result is None and not create:
            return None
        return validate_thread(self.draft,candidate,result,halted=False)


class CorrespondenceWorkspace(SavedRecipientHistory):
    history_only = False

    def __init__(self, workspace, draft, fields):
        super().__init__(workspace, draft)
        self.supplier = parse_supplier(fields)

    def contact(self,email,source,observed):
        return dict(scheme=self.supplier['scheme'],identifier=self.supplier['identifier'],
                    organization_name=self.supplier['name'],email=email,source_url=source,
                    observed_at=observed)

    def preview(self,contact,path):
        return _for_draft(self.draft,self._call('recipient_preview',supplier=self.supplier,
                              recipient=contact,evidence_path=path))

    def save(self,contact,path,expected,*,confirmed=None):
        self.workspace._permit()
        if confirmed is not True:
            raise PermissionError('explicit local confirmation required')
        expected=_for_draft(self.draft,expected)
        result=self._record(self._call('recipient_save',supplier=self.supplier,recipient=contact,
            evidence_path=path,expected_recipient_id=expected['recipient_id'],confirmed=True))
        if result['candidate']!=expected:
            raise ValueError('saved recipient differs from preview')
        return result

    def review_recipient_history(self,candidate):
        """Read-only comparison against bounded, exact-draft local history."""
        self.workspace._permit()
        candidate=_for_draft(self.draft,candidate)
        result=_recipient_history_review(candidate,self.history())
        self.workspace._permit()
        return result

    def preview_event(self, record, kind, path):
        """Read only an explicitly selected local file; pin the current history."""
        self.workspace._permit()
        if type(kind) is not str or kind not in _KINDS:
            raise ValueError('unsupported local event kind')
        current=self.thread(record)
        if current is None or len(current['events'])>=MAX_EVENTS:
            raise ValueError('open thread with available capacity required')
        reference=fingerprint(path,halted=False,halt_check=self.workspace.blocked_check)
        self.workspace._permit()
        if any(e['evidence_reference']==reference for e in current['events']):
            raise ValueError('duplicate thread evidence')
        return dict(thread_id=current['thread_id'],head=current['head_sha256'],
                    kind=kind,evidence=reference)

    def save_event(self, record, path, expected, *, confirmed=None):
        """Commit an exact locally reviewed event via the runtime CAS."""
        self.workspace._permit()
        if confirmed is not True:
            raise PermissionError('explicit local event confirmation required')
        _shape(expected,{'thread_id','head','kind','evidence'})
        if type(expected['kind']) is not str or expected['kind'] not in _KINDS:
            raise ValueError('unsupported local event kind')
        parse_reference(expected['evidence'])
        candidate=self._record(record)['candidate']
        prior=self.thread(record)
        if (prior is None or prior['thread_id']!=expected['thread_id'] or
                prior['head_sha256']!=expected['head'] or len(prior['events'])>=MAX_EVENTS or
                any(e['evidence_reference']==expected['evidence'] for e in prior['events'])):
            raise ValueError('thread changed or unavailable; inspect again')
        result=validate_thread(self.draft,candidate,self._call('thread_append',
            recipient_id=candidate['recipient_id'],supplier=self.supplier,
            kind=expected['kind'],evidence_path=path,expected_head=expected['head'],
            expected_evidence=expected['evidence'],confirmed=True),halted=False)
        events=result['events']
        if (result['thread_id']!=prior['thread_id'] or len(events)!=len(prior['events'])+1 or
                events[:-1]!=prior['events'] or events[-1]['kind']!=expected['kind'] or
                events[-1]['evidence_reference']!=expected['evidence']):
            raise ValueError('saved event differs from reviewed event')
        return result


    def preview_followup(self, record):
        """Compose a historical, nonbinding local draft; never read evidence bytes."""
        self.workspace._permit()
        candidate=self._record(record)['candidate']
        current=self.thread(record)
        result=preview_followup_snapshot(self.draft,candidate,current)
        self.workspace._permit()
        return result


    def retain_followup(self, record, archive, expected, *, now, confirmed=None):
        """Bind a protected local snapshot to the exact reviewed thread.

        Trusted caller owns the archive, clock and writer serialization.
        No thread event is registered and no message is transmitted.
        """
        from .diplomat_followup import retain_reviewed_followup
        return retain_reviewed_followup(archive, expected,
            preview=lambda:self.preview_followup(record), permit=self.workspace._permit,
            now=now, confirmed=confirmed)

    def recall_followup(self, record, archive, expected, *, now, confirmed=None):
        """Recall only a snapshot matching the current canonical local preview."""
        from .diplomat_followup import recall_reviewed_followup
        return recall_reviewed_followup(archive, expected,
            preview=lambda:self.preview_followup(record), permit=self.workspace._permit,
            now=now, confirmed=confirmed)


    def export_followup(self, record, path, expected, *, confirmed=None):
        """Export exact reviewed bytes; return a separate local event preview."""
        self.workspace._permit()
        if confirmed is not True:
            raise PermissionError('explicit local export confirmation required')
        current=self.preview_followup(record)
        if type(expected) is not dict or current!=expected:
            raise ValueError('follow-up changed; preview again')
        payload = render_followup(current)
        reference=write_reviewed_text(path,payload,permit=self.workspace._permit)
        event=self.preview_event(record,'LOCAL_FOLLOWUP_DRAFT',path)
        if (event['head']!=current['head'] or event['thread_id']!=current['thread_id'] or
                event['evidence']!=reference):
            raise ValueError('export not registered; history or bytes changed')
        return event


def request_evidence_comparison(controller, record, *, choose, still_current,
                                thread=None, event_sha256=None):
    """Keep the saved selection fixed across the file dialog and comparison."""
    def check():
        controller.workspace._permit()
        if still_current() is not True:
            raise ValueError('saved selection changed')

    if (thread is None) != (event_sha256 is None):
        raise ValueError('complete event selection required')
    check()
    selected_file = choose()
    check()
    if not selected_file:
        return None
    if thread is None:
        result = controller.compare_evidence(record, selected_file)
    else:
        result = controller.compare_event(record, thread, event_sha256, selected_file)
    check()
    return result


def evidence_comparison_text(record, result):
    """Display only historical details and the two fingerprints."""
    candidate = record['candidate']
    contact = candidate['recipient']
    if (candidate['recipient_id'] != result['recipient_id']
            or candidate['evidence_reference'] != result['expected_reference']):
        raise ValueError('recipient evidence selection changed')
    expected, size = parse_reference(result['expected_reference'])
    actual, observed_size = parse_reference(result['observed_reference'])
    headline = ('Selected file matches the saved evidence.' if result['byte_match']
                else 'Selected file differs from the saved evidence. Check the original file.')
    details = '\n'.join((
        headline, 'This comparison checks file contents only. Contact permission remains unverified.',
        '', contact['organization_name'] + '  |  ' + contact['email'],
        'Recorded ' + record['recorded_at'], '',
        f'Saved SHA-256  ·  {size:,} bytes', expected,
        f'Selected SHA-256  ·  {observed_size:,} bytes', actual, '',
        'Recipient record', result['recipient_id'], 'Quotation draft', result['draft_id']))
    return headline, details


def event_comparison_text(event, result):
    """Render the exact historical selection without a filename or file contents."""
    if (event['event_sha256'] != result['event_sha256'] or event['thread_id'] != result['thread_id']
            or event['evidence_reference'] != result['expected_reference']):
        raise ValueError('event evidence selection changed')
    expected, size = parse_reference(result['expected_reference'])
    observed, actual_size = parse_reference(result['observed_reference'])
    headline = ('Selected file matches the saved event.' if result['byte_match']
                else 'Selected file differs from the saved event. Check the original file.')
    return headline, '\n'.join((
        headline, 'Only file contents were compared. This does not verify a reply or delivery.',
        '', f"Event {event['sequence']}  ·  {event['kind']}  ·  {event['recorded_at']}",
        f'Saved SHA-256  ·  {size:,} bytes', expected,
        f'Selected SHA-256  ·  {actual_size:,} bytes', observed,
        'Event ID', result['event_sha256'], 'Thread head', result['head_sha256'],
        'Recipient record', result['recipient_id'], 'Quotation draft', result['draft_id']))


def open_correspondence_window(parent, controller, *, smoke=False):
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
    from tkinter.scrolledtext import ScrolledText
    import sys
    from .followup_controls import request_archive_action
    from .workspace_host import open_workspace
    archive_supported = sys.platform == 'win32'
    window, content = open_workspace(parent, 'Operator | Local correspondence', 900, 720)
    ttk.Label(content,text='LOCAL CORRESPONDENCE — DO NOT SEND',font=('Segoe UI',16)).pack(pady=5)
    ttk.Label(content,text='Fixed RFQ: '+controller.scope['draft_id'],wraplength=850).pack()
    if controller.history_only:
        supplier = controller.scope['supplier']
        caption = (f"Saved supplier {supplier['scheme']} / {supplier['identifier']} · Read only. "
                   "Reenter the supplier declaration in Operator to create records.")
    else:
        caption = ('Declared supplier ' + controller.supplier['name']
                   + ' | Identity, evidence and contact permission unverified.')
    ttk.Label(content, text=caption, wraplength=850).pack(pady=3)
    form=ttk.Frame(content); form.pack(fill='x',padx=10)
    fields={key:tk.StringVar(master=window) for key in ('email','source','observed')}
    for row,(key,label) in enumerate((('email','Declared role mailbox'),('source','HTTPS contact source (not opened)'),
                                      ('observed','Observation time (ISO UTC/offset)'))):
        ttk.Label(form,text=label).grid(row=row,column=0,sticky='w')
        ttk.Entry(form,textvariable=fields[key]).grid(row=row,column=1,sticky='ew',padx=5,pady=2)
    form.columnconfigure(1,weight=1)
    path=None; prepared=None; prepared_review=None; pending_event=None; pending_followup=None
    records: dict[str, dict] = {}
    timer=None; closed=False
    selection_revision=0
    inspected = None
    event_choice = tk.StringVar(master=window)
    event_row = ttk.Frame(content)
    event_picker = ttk.Combobox(event_row, textvariable=event_choice, state='disabled')
    status=ttk.Label(content,text='Choose evidence and preview before saving.',wraplength=850)
    status.pack(fill='x',padx=10,pady=3)
    selected=tk.StringVar(master=window)
    selection=ttk.Frame(content)
    picker=ttk.Combobox(selection,textvariable=selected,state='readonly',values=())
    output=ScrolledText(content,height=14,wrap='word',state='disabled')
    overview=ThreadOverview(content,before=output)
    def write(value):
        output.configure(state='normal'); output.delete('1.0','end')
        output.insert('end',value); output.configure(state='disabled')
    def invalidate(*_):
        nonlocal prepared,prepared_review,pending_event,pending_followup,selection_revision
        nonlocal inspected
        selection_revision+=1
        inspected = None
        event_choice.set('')
        event_picker.configure(values=(), state='disabled')
        compare_event_button.configure(state='disabled')
        scout_button.configure(state='disabled')
        prepared=None; prepared_review=None; pending_event=None; pending_followup=None; write('')
        overview.clear()
        status.configure(text='Selection or preview cleared; review exact local history again.')
    def clear():
        nonlocal path
        path=None; invalidate(); records.clear(); selected.set(''); picker.configure(values=())
    def args():
        return controller.contact(*(fields[key].get() for key in ('email','source','observed'))),path
    def choose():
        nonlocal path
        controller.workspace._permit()
        value=filedialog.askopenfilename(parent=window,title='Select local evidence for fingerprinting')
        controller.workspace._permit()
        if value:
            path=value; invalidate(); status.configure(text='Evidence selected; preview required.')
    def preview():
        nonlocal prepared,prepared_review
        invalidate()
        contact,file=args()
        candidate=controller.preview(contact,file)
        review=controller.review_recipient_history(candidate)
        lines=['Historical declaration review (local, unverified):',
               f"Compared {len(review['history_ids'])} retained same-draft declarations.",
               f"Different organization, mailbox or source: {len(review['conflicting_ids'])}."]
        lines.extend('Conflicting declaration: '+key for key in review['conflicting_ids'])
        if review['truncated']:
            lines.append('History truncated: additional declarations were not compared.')
        lines.append('Absence of a conflict is not identity or contact verification.')
        prepared=candidate; prepared_review=review
        write(render_correspondence(controller.draft,prepared,halted=False)+'\n\nEvidence: '+
              prepared['evidence_reference']+'\n\n'+'\n'.join(lines))
        status.configure(text='Local preview only; no saved declaration or permission.')
        return prepared
    def refresh(key=None):
        invalidate()
        result=controller.history()
        records.clear(); records.update((r['candidate']['recipient_id'],r) for r in result['rows'])
        picker.configure(values=tuple(records)); selected.set(key if key in records else '')
        status.configure(text=f"{len(records)} historical declarations"+(' (truncated)' if result['truncated'] else '')+'. Select an exact fingerprint.')
        return result
    def selection_details(_event=None):
        record = records.get(selected.get())
        if record:
            contact = record['candidate']['recipient']
            status.configure(text=contact['organization_name'] + '  |  ' + contact['email']
                             + '  |  Recorded ' + record['recorded_at'])
    def event_changed(*_):
        nonlocal selection_revision
        if inspected is None:
            return
        selection_revision += 1
        write('')
        state = 'normal' if event_choice.get() else 'disabled'
        compare_event_button.configure(state=state)
        scout_button.configure(state=state)
        status.configure(text='Check the saved source or compare a local file. No message will be sent.')

    def inspect_event_source():
        write('')
        index = selection_index(event_picker)
        key = selected.get()
        record = records.get(key)
        revision = selection_revision
        thread = inspected
        if (thread is None or not 0 <= index < len(thread['events']) or record is None
                or record['candidate']['recipient_id'] != key):
            raise ValueError('select a saved recipient and event')
        event = thread['events'][index]
        text = controller.event_scout_text(record, thread, event['event_sha256'])
        controller.workspace._permit()
        if (closed or revision != selection_revision or selected.get() != key
                or records.get(key) is not record or inspected is not thread
                or selection_index(event_picker) != index):
            raise ValueError('correspondence selection changed')
        write(text)
        status.configure(text='Local snapshot only. Check again for updated holds. Sending disabled.')

    def compare_file(file=None, *, event_mode=False):
        thread = event = None
        if event_mode:
            index = selection_index(event_picker)
            if inspected is None or not 0 <= index < len(inspected['events']):
                raise ValueError('inspect history and select a saved event')
            thread = inspected
            event = thread['events'][index]
            write('')
            status.configure(text='Choose a local file to compare with this saved event.')
        else:
            invalidate()
        key = selected.get()
        record = records.get(key)
        if record is None:
            status.configure(text='Refresh history and select a saved recipient first.')
            return
        revision = selection_revision

        def still_current():
            return (not closed and selection_revision == revision and selected.get() == key
                    and records.get(key) is record and record['candidate']['recipient_id'] == key)

        def pick_file():
            if smoke and file is not None:
                return file
            return filedialog.askopenfilename(parent=window,
                title=('Compare a local file with saved event evidence (up to 16 MiB)' if event_mode
                       else 'Compare a local file with saved recipient evidence (up to 16 MiB)'))

        try:
            result = request_evidence_comparison(controller, record, choose=pick_file,
                                                 still_current=still_current, thread=thread,
                                                 event_sha256=event['event_sha256'] if event else None)
        except EvidenceError:
            controller.workspace._permit()
            if still_current():
                status.configure(text='Could not compare this file. Select a readable local file '
                                      'between 1 byte and 16 MiB and leave it unchanged during the check.')
            return
        if result is None:
            status.configure(text='Comparison cancelled. No file was checked.')
            return
        if event_mode:
            headline, details = event_comparison_text(event, result)
        else:
            headline, details = evidence_comparison_text(record, result)
        write(details)
        status.configure(text=headline)
        return result
    def save(auto=False):
        if prepared is None or prepared_review is None: raise ValueError('preview required')
        expected=prepared; expected_review=prepared_review; original=args()
        if not (smoke and auto) and not messagebox.askyesno('Save unverified local declaration',
                'Save this exact local declaration? No contact permission.\n'+expected['recipient_id'],parent=window):
            return None
        if prepared!=expected or prepared_review!=expected_review or args()!=original:
            raise ValueError('preview changed')
        if controller.review_recipient_history(expected)!=expected_review:
            raise ValueError('recipient history changed; preview again')
        result=controller.save(original[0],original[1],expected,confirmed=True)
        refresh(expected['recipient_id'])
        return result
    def inspect(create=False,auto=False):
        nonlocal inspected
        invalidate()
        key=selected.get()
        if key not in records: raise ValueError('select exact saved recipient')
        record=records[key]
        if create and not (smoke and auto) and not messagebox.askyesno('Local thread only',
                'Open local history? No message is sent.\n'+key,parent=window):
            return None
        if selected.get()!=key or records.get(key)!=record: raise ValueError('selection changed')
        thread=controller.thread(record,create=create,confirmed=True if create else None)
        lines=[render_correspondence(controller.draft,record['candidate'],halted=False),
               '', 'HISTORICAL LOCAL THREAD — NOT DELIVERY OR AUTHENTICATED REPLY']
        if thread is None:
            lines.append('No saved thread.')
        else:
            if thread['events']:
                inspected = thread
                labels = tuple(f"{e['sequence']}  ·  {e['kind']}  ·  {e['recorded_at']}"
                               for e in thread['events'])
                event_picker.configure(values=labels, state='readonly')
                status.configure(text='Choose a saved event to check Scout evidence or compare a local file.')
            else:
                status.configure(text='This thread has no saved events yet.')
            lines.extend(('Thread: '+thread['thread_id'],'Head: '+thread['head_sha256']))
            for event in thread['events']:
                lines.append(f"{event['sequence']} | {event['kind']} | {event['recorded_at']} | {event['evidence_reference']}")
        write('\n'.join(lines))
        overview.display(thread)
        return thread
    def followup():
        nonlocal pending_followup
        invalidate()
        key=selected.get()
        if key not in records: raise ValueError('select exact saved recipient')
        result=controller.preview_followup(records[key])
        pending_followup=(key,result)
        write(render_followup(result))
        status.configure(text='Historical local preview only; no saved draft, message or authority.')
        return result
    def archive_operation(action,auto=False):
        if not archive_supported:
            raise PermissionError('protected archive requires Windows')
        controller.workspace._permit()
        key=selected.get()
        if key not in records:
            raise ValueError('select exact saved recipient')
        record=records[key]
        candidate=controller._record(record)['candidate']
        if candidate['recipient_id']!=key:
            raise ValueError('recipient selection changed')
        original=pending_followup
        if action == 'forget':
            expected = None
        elif original is None or original[0] != key:
            raise ValueError('preview local follow-up first')
        else:
            expected = original[1]
        revision=selection_revision
        draft_id=controller.scope['draft_id']

        def still_current():
            return (not closed and selection_revision==revision and selected.get()==key
                    and records.get(key) is record
                    and (action=='forget' or pending_followup is original))

        def confirm():
            if smoke and auto:
                return True
            description={
                'retain':'Encrypt and retain this exact unsent local draft (30-day recall limit)?',
                'recall':'Check whether the retained draft matches this exact reviewed preview?',
                'forget':'Remove the retained draft for this exact historical selection? This is not secure disk erasure.',
            }[action]
            detail='\nDraft: '+draft_id+'\nRecipient: '+key
            if expected is not None:
                detail+='\nReviewed head: '+expected['head']
            return messagebox.askyesno('Protected local draft only',
                description+'\nNo transmission or contact authority.'+detail,parent=window)

        state=request_archive_action(action,draft_id,key,expected=expected,
            permit=controller.workspace._permit,still_current=still_current,confirm=confirm,
            dispatch=lambda operation,**inputs:controller.workspace.action(
                operation,controller.workspace.plan_id,**inputs))
        if state is None:
            return None
        if action=='forget':
            invalidate()
        messages={
            'RETAINED':'Encrypted local draft retained; no event recorded or message sent.',
            'MATCHED':'Retained draft matches the reviewed local preview; no external authority.',
            'FORGOTTEN':'Retained local draft removed; secure erasure is not guaranteed.',
            'ABSENT':('No retained draft for this exact selection.' if action=='forget'
                      else 'No unexpired retained draft for this exact preview.'),
        }
        status.configure(text=messages[state])
        return state

    def export_followup(file=None,auto=False):
        nonlocal pending_event
        if pending_followup is None:
            raise ValueError('preview local follow-up first')
        original=pending_followup
        key,expected=original
        controller.workspace._permit()
        if file is None:
            file=filedialog.asksaveasfilename(parent=window,title='Export new local text draft',
                defaultextension='.txt',filetypes=(('Text draft','*.txt'),))
        controller.workspace._permit()
        if not file: return None
        if not (smoke and auto) and not messagebox.askyesno('Export local draft only',
                'Create a new local text file containing the reviewed draft? No transmission.\n'
                +expected['head'],parent=window):
            return None
        if pending_followup!=original or selected.get()!=key or key not in records:
            raise ValueError('follow-up preview changed')
        event=controller.export_followup(records[key],file,expected,confirmed=True)
        event_kind.set('LOCAL_FOLLOWUP_DRAFT')
        invalidate()
        pending_event=(key,file,event)
        write('EXPORTED LOCAL DRAFT — NOT REGISTERED OR SENT\n'
              +'Thread: '+event['thread_id']+'\nHead: '+event['head']+'\nEvidence: '+event['evidence'])
        status.configure(text='File created. Review and record local event separately. Never send.')
        return event
    event_kind=tk.StringVar(master=window,value='SIMULATED_REPLY')
    def prepare_event(file=None):
        nonlocal pending_event
        invalidate()
        key=selected.get()
        kind=event_kind.get()
        if key not in records: raise ValueError('select exact saved recipient')
        controller.workspace._permit()
        if file is None:
            file=filedialog.askopenfilename(parent=window,title='Select local event evidence')
        controller.workspace._permit()
        if not file: return None
        if selected.get()!=key or event_kind.get()!=kind or key not in records:
            raise ValueError('event selection changed')
        expected=controller.preview_event(records[key],kind,file)
        pending_event=(key,file,expected)
        write('LOCAL EVENT PREVIEW — NOT AUTHENTICATED OR SENT\n'
              +'Recipient: '+key+'\nThread: '+expected['thread_id']+'\nHead: '+expected['head']
              +'\nKind: '+kind+'\nEvidence: '+expected['evidence'])
        status.configure(text='Review exact event and fingerprint before recording locally.')
        return expected
    def commit_event(auto=False):
        if pending_event is None: raise ValueError('preview local event first')
        original=pending_event
        key,file,expected=original
        if not (smoke and auto) and not messagebox.askyesno('Record local event only',
                'Record '+expected['kind']+' against this exact history? No delivery or authentication.\n'
                +expected['head']+'\n'+expected['evidence'],parent=window):
            return None
        if (pending_event!=original or selected.get()!=key or key not in records or
                event_kind.get()!=expected['kind']):
            raise ValueError('event preview changed')
        result=controller.save_event(records[key],file,expected,confirmed=True)
        if inspect()!=result: raise ValueError('saved thread readback changed')
        status.configure(text='Local event recorded; no message sent or reply authenticated.')
        return result
    def guarded(callback):
        def run():
            try: return callback()
            except (ValueError,PermissionError,OSError,sqlite3.Error,RuntimeError,TypeError,KeyError) as exc:
                clear(); status.configure(text='Local correspondence unavailable ('+type(exc).__name__+'). Select evidence again.')
        return run
    buttons=ttk.Frame(content); buttons.pack(before=form, pady=3)
    for label,callback in (('Choose evidence',choose),('Preview',preview),('Save declaration',save),('Refresh history',refresh)):
        if not controller.history_only or callback is refresh:
            ttk.Button(buttons,text=label,command=guarded(callback)).pack(side='left',padx=3)
    selection.pack(before=form, fill='x',padx=10,pady=3)
    picker.pack(side='left', fill='x', expand=True)
    picker.bind('<<ComboboxSelected>>', selection_details)
    ttk.Button(selection, text='Compare evidence…', command=guarded(compare_file)).pack(
        side='right', padx=(6, 0))
    controls=ttk.Frame(content); controls.pack(before=form, pady=3)
    ttk.Button(controls,text='Inspect history',command=guarded(inspect)).pack(side='left',padx=3)
    event_row.pack(before=form, fill='x', padx=10, pady=3)
    ttk.Label(event_row, text='Saved event').pack(side='left', padx=(0, 6))
    event_picker.pack(side='left', fill='x', expand=True)
    compare_event_button = ttk.Button(event_row, text='Compare event file…', state='disabled',
                                      command=guarded(lambda: compare_file(event_mode=True)))
    compare_event_button.pack(side='right', padx=(6, 0))
    scout_button = ttk.Button(event_row, text='Scout evidence', state='disabled',
                              command=guarded(inspect_event_source))
    scout_button.pack(side='right', padx=(6, 0))
    event_choice.trace_add('write', event_changed)
    if controller.history_only:
        form.pack_forget()
    else:
        ttk.Button(controls,text='Open local thread',command=guarded(lambda:inspect(True))).pack(side='left',padx=3)
        event_controls=ttk.Frame(content); event_controls.pack(before=form, pady=3)
        ttk.Label(event_controls,text='Local event kind').pack(side='left',padx=3)
        ttk.Combobox(event_controls,textvariable=event_kind,state='readonly',width=29,
                     values=tuple(sorted(_KINDS))).pack(side='left',padx=3)
        ttk.Button(event_controls,text='Choose and preview event',command=guarded(prepare_event)).pack(side='left',padx=3)
        ttk.Button(event_controls,text='Record local event',command=guarded(commit_event)).pack(side='left',padx=3)
        ttk.Button(controls,text='Preview local follow-up',command=guarded(followup)).pack(side='left',padx=3)
        ttk.Button(controls,text='Export local follow-up',command=guarded(export_followup)).pack(side='left',padx=3)
        archive_controls=ttk.Frame(content); archive_controls.pack(before=form,pady=3)
        ttk.Label(archive_controls,text='Protected local drafts' if archive_supported else
                  'Protected local drafts (Windows only)').pack(side='left',padx=3)
        for label,action in (('Retain','retain'),('Check retained','recall'),('Forget','forget')):
            ttk.Button(archive_controls,text=label,
                       state='normal' if archive_supported else 'disabled',
                       command=guarded(lambda action=action:archive_operation(action))).pack(side='left',padx=3)
    event_kind.trace_add('write',invalidate)
    output.pack(fill='both',expand=True,padx=10,pady=4)
    for var in fields.values(): var.trace_add('write',invalidate)
    selected.trace_add('write',invalidate)
    def monitor():
        nonlocal timer
        if closed: return
        if controller.workspace.blocked_check() is not False:
            clear(); status.configure(text='Halted or busy; prior display cleared.')
        timer=window.after(250,monitor)
    def destroyed(event):
        nonlocal closed
        if event.widget is window:
            closed=True
            if timer is not None:
                try: window.after_cancel(timer)
                except tk.TclError: pass
    window.bind('<Destroy>',destroyed,add='+')
    monitor()
    if controller.history_only:
        guarded(refresh)()
    if smoke:
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from datetime import datetime, timezone
        def check_event_view():
            scout_button.invoke()
            shown = output.get('1.0', 'end')
            if inspected is None or not inspected['events']:
                raise RuntimeError('event inspection lost selection')
            event = inspected['events'][0]
            if (any(pin not in shown for pin in (selected.get(), inspected['head_sha256'],
                    event['event_sha256'], event['evidence_reference'], 'OWNER_APPROVAL_REQUIRED'))
                    or 'quotes@example.org' in shown or str(output.cget('state')) != 'disabled'):
                raise RuntimeError('event source inspection failed')

        with TemporaryDirectory() as temp:
            file=Path(temp)/'owned-contact.txt'; file.write_bytes(b'Synthetic contact declaration only')
            if controller.history_only:
                if not records or form.winfo_manager():
                    raise RuntimeError('recipient history did not open in read-only mode')
                selected.set(next(iter(records)))
                if not compare_file(str(file))['byte_match'] or inspect() is None:
                    raise RuntimeError('recipient evidence failed after reopening with a blank form')
                reply = Path(temp) / 'owned-reopened-reply.txt'
                reply.write_bytes(b'Synthetic simulated reply; not an external message')
                event_picker.current(0)
                check_event_view()
                if compare_file(str(reply), event_mode=True)['byte_match'] is not True:
                    raise RuntimeError('saved reply failed in read-only history')
                return window
            path=str(file)
            fields['email'].set('quotes@example.org')
            fields['source'].set('https://example.org/contact')
            fields['observed'].set(datetime.now(timezone.utc).isoformat())
            candidate=preview()
            if 'Historical declaration review' not in output.get('1.0','end'):
                raise RuntimeError('recipient GUI historical review missing')
            record=save(auto=True)
            if record['candidate']!=candidate or inspect() is not None:
                raise RuntimeError('recipient GUI preview/save failed')
            if (compare_file(str(file))['byte_match'] is not True
                    or 'matches' not in status.cget('text') or file.name in output.get('1.0','end')):
                raise RuntimeError('recipient GUI evidence match failed')
            other=Path(temp)/'owned-different.txt'
            other.write_bytes(b'Different evidence')
            if (compare_file(str(other))['byte_match'] is not False
                    or 'differs' not in status.cget('text') or other.name in output.get('1.0','end')):
                raise RuntimeError('recipient GUI evidence difference failed')
            if compare_file('') is not None or output.get('1.0','end-1c'):
                raise RuntimeError('recipient GUI cancelled check retained prior evidence')
            if (compare_file(str(Path(temp)/'missing.txt')) is not None
                    or 'Could not compare' not in status.cget('text') or output.get('1.0','end-1c')):
                raise RuntimeError('recipient GUI missing file guidance failed')
            thread=inspect(True,auto=True)
            if thread is None or thread['events'] or inspect()!=thread:
                raise RuntimeError('correspondence GUI thread history failed')
            if 'HISTORICAL LOCAL THREAD' not in output.get('1.0','end'):
                raise RuntimeError('correspondence GUI display failed')
            reply=Path(temp)/'owned-simulated-reply.txt'
            reply.write_bytes(b'Synthetic simulated reply; not an external message')
            expected=prepare_event(str(reply))
            updated=commit_event(auto=True)
            if (len(updated['events'])!=1 or updated['events'][0]['evidence_reference']!=expected['evidence']
                    or inspect()!=updated or 'SIMULATED_REPLY' not in output.get('1.0','end')):
                raise RuntimeError('correspondence GUI event readback failed')
            draft_preview=followup()
            if (draft_preview['head']!=updated['head_sha256']
                    or draft_preview['evidence_reference']!=expected['evidence']
                    or 'LOCAL FOLLOW-UP DRAFT' not in output.get('1.0','end')
                    or inspect()!=updated):
                raise RuntimeError('correspondence GUI follow-up preview failed')
            draft_preview=followup()
            if archive_supported:
                if archive_operation('retain',auto=True)!='RETAINED':
                    raise RuntimeError('correspondence GUI protected retention failed')
                if archive_operation('recall',auto=True)!='MATCHED':
                    raise RuntimeError('correspondence GUI protected matching failed')
                if inspect()!=updated:
                    raise RuntimeError('archive operation changed local thread')
                if archive_operation('forget',auto=True)!='FORGOTTEN':
                    raise RuntimeError('correspondence GUI protected deletion failed')
                draft_preview=followup()
                if archive_operation('recall',auto=True)!='ABSENT':
                    raise RuntimeError('forgotten draft unexpectedly recalled')
                if inspect()!=updated:
                    raise RuntimeError('archive deletion changed local thread')
                draft_preview=followup()
            exported=Path(temp).resolve()/'owned-followup.txt'
            displayed = output.get('1.0', 'end-1c')
            export_event=export_followup(str(exported),auto=True)
            if displayed.encode('utf-8') != exported.read_bytes():
                raise RuntimeError('follow-up display and export differ')
            if (export_event['head']!=draft_preview['head'] or
                    export_event['evidence']!=fingerprint(exported,halted=False)):
                raise RuntimeError('correspondence GUI follow-up export failed')
            registered=commit_event(auto=True)
            if (len(registered['events'])!=2 or
                    registered['events'][-1]['kind']!='LOCAL_FOLLOWUP_DRAFT' or
                    registered['events'][-1]['evidence_reference']!=export_event['evidence']):
                raise RuntimeError('correspondence GUI follow-up registration failed')
            event_picker.current(0)
            if (compare_event_button.instate(['disabled'])
                    or compare_file(str(reply), event_mode=True)['byte_match'] is not True
                    or reply.name in output.get('1.0','end')):
                raise RuntimeError('saved reply comparison failed')
            check_event_view()
            event_picker.current(1)
            if (output.get('1.0','end-1c')
                    or compare_file(str(reply), event_mode=True)['byte_match'] is not False
                    or compare_file('', event_mode=True) is not None or output.get('1.0','end-1c')):
                raise RuntimeError('event comparison mismatch or cancellation failed')
            if tuple(label.cget('text') for label in overview.values)!=thread_values(registered):
                raise RuntimeError('correspondence GUI thread overview mismatch')
            selected.set('')
            if (not compare_event_button.instate(['disabled']) or not scout_button.instate(['disabled'])
                    or event_picker.get() or output.get('1.0', 'end-1c')):
                raise RuntimeError('stale event controls after recipient change')
            if any(label.cget('text') for label in overview.values):
                raise RuntimeError('correspondence GUI selection did not clear overview')
    return window
