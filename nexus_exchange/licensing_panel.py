"""Native read-only qualification prioritization and owner-side review controls."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tkinter import ttk, filedialog, messagebox, simpledialog

from .account_vault import _unique_pairs, _invalid_constant
from .licensing import MAX_BYTES, import_candidates, project, review, deactivate, stage_scout, declare_scout
from .licensing_vault import LicensingVault
from .licensing_audit import audit_retained, prepare_retained_refresh
from .licensing_scout import read_queue
from .licensing_scenario import MAX_SCENARIO_BYTES, evaluate_current_scenario
from .licensing_evidence import read_local as _read_local, require_digest, MAX_EVIDENCE_BYTES

_STATUS = {
    'NO_REVIEWED_REQUIREMENT': 'Priority · owner reviewed: none required',
    'CURRENT_REVIEWED_LICENSE': 'Priority · current owner-reviewed license',
    'LICENSE_HOLD': 'Hold · missing or inactive qualification',
    'REVIEW_REQUIRED': 'Review required', 'PAUSED': 'Paused · runtime halted',
    'OWNER_REVIEW_CURRENT': 'Current · owner reviewed', 'INACTIVE': 'Inactive',
    'OUTSIDE_VALIDITY': 'Not yet valid / expired',
}


def _tree(parent, headings, height):
    frame = ttk.Frame(parent)
    frame.pack(fill='both', expand=True)
    tree = ttk.Treeview(frame, columns=tuple(headings), show='tree headings', height=height,
                        selectmode='browse')
    tree.heading('#0', text='Opportunity / qualification')
    tree.column('#0', width=230, minwidth=110)
    for key, label in headings.items():
        tree.heading(key, text=label)
        tree.column(key, width=190 if key == 'status' else 100, minwidth=85)
    bar = ttk.Scrollbar(frame, orient='vertical', command=tree.yview)
    tree.configure(yscrollcommand=bar.set)
    tree.pack(side='left', fill='both', expand=True)
    bar.pack(side='right', fill='y')
    return tree


def install(parent, directory, blocked, halt_check):
    vault = LicensingVault(directory)
    last = None
    timer = None
    scout_rows = {}
    ttk.Label(parent, text='Licensing & commercial authority',
              font=('Segoe UI', 13, 'bold')).pack(anchor='w')
    ttk.Label(parent, text='Research priority only. Historical proposals remain unverified. No match means no current owner-reviewed record for the exact entity and scope.',
              wraplength=640).pack(anchor='w')
    feedback = ttk.Label(parent, wraplength=640)
    feedback.pack(anchor='w')
    controls = ttk.Frame(parent)
    controls.pack(fill='x')
    leads = _tree(parent, {'status': 'Priority / hold', 'requirements': 'Requirements'}, 4)
    lead_detail = ttk.Label(parent, wraplength=640)
    lead_detail.pack(anchor='w')
    registry_controls = ttk.Frame(parent)
    registry_controls.pack(fill='x')
    ttk.Label(registry_controls, text='Qualification registry').pack(side='left')
    registry = _tree(parent, {'status': 'Review status', 'expires': 'Expires (UTC)', 'recheck': 'Recheck (days)'}, 5)
    scout_frame = ttk.Frame(parent)
    scout_summary = ttk.Label(scout_frame, wraplength=640)
    scout_summary.pack(anchor='w')
    scout_tree = _tree(scout_frame, {'status': 'Qualification', 'source': 'Source'}, 3)
    scout_detail = ttk.Label(scout_frame, wraplength=640)
    scout_detail.pack(anchor='w')
    scout_actions = ttk.Frame(scout_frame)
    scout_actions.pack(fill='x')

    def today():
        return datetime.now(timezone.utc).date()

    def allowed(*, inactive=False):
        return blocked() is False and (inactive or halt_check() is False)

    def hide_scout():
        scout_rows.clear()
        scout_tree.delete(*scout_tree.get_children())
        scout_detail.configure(text='')
        scout_summary.configure(text='')
        scout_frame.pack_forget()

    def describe_scout(_event=None):
        choices = scout_tree.selection()
        row = scout_rows.get(choices[0]) if len(choices) == 1 else None
        if row is None:
            scout_detail.configure(text='Select a historical lead to inspect its provenance and holds.')
            return
        scout_detail.configure(text=f'{row["source_url"]}\nObserved: {row["retrieved_at"]}\n'
            f'Lead: {row["key"]}\nObservation: {row["observation_sha256"]}\n'
            + 'Holds: ' + ', '.join(row['blockers']))

    def toggle_scout():
        if scout_frame.winfo_manager():
            hide_scout()
            return
        if not allowed():
            feedback.configure(text='Scout queue paused. Resume offline when idle.')
            return
        try:
            view = read_queue(Path(directory) / 'scout-leads.sqlite3',
                              now=datetime.now(timezone.utc), halt_check=lambda: not allowed())
            if not allowed():
                raise PermissionError
        except (OSError, ValueError, TypeError, KeyError, RecursionError, sqlite3.Error):
            hide_scout()
            feedback.configure(text='Scout archive unavailable or paused. No qualification status inferred.')
            return
        for index, row in enumerate(view['candidates']):
            item = 's:' + str(index)
            scout_rows[item] = row
            scout_tree.insert('', 'end', iid=item, text=row['title'],
                              values=('Review required', row['source']))
        scout_summary.configure(text=f'{view["returned"]} historical leads · '
            f'{view["archive_matched"]} archive matches · '
            f'{view["excluded_historical_awards"]} historical awards omitted in scanned rows. '
            + ('Partial queue. ' if view['incomplete'] else '')
            + 'Requirements unknown; no registry changes or authority. Close and reopen to refresh.')
        describe_scout()
        scout_frame.pack(fill='both', expand=True, before=registry_controls)

    def stage_selected_scout():
        choices = scout_tree.selection()
        row = scout_rows.get(choices[0]) if len(choices) == 1 else None
        if row is None or not allowed():
            feedback.configure(text='Select a historical Scout lead while idle and resumed.')
            return
        try:
            current = vault.load()
            entity = simpledialog.askstring('Local entity scope',
                'Pseudonymous entity ID (lowercase letters, digits, hyphens; no private identifiers):',
                parent=parent)
            if entity is None:
                return
            if not allowed():
                raise PermissionError
            if not messagebox.askyesno('Retain historical candidate',
                'Entity: ' + entity + '\nLead: ' + row['title'] + '\nSource: ' + row['source_url'] +
                '\nObservation: ' + row['observation_sha256'] +
                '\n\nStore only local pending metadata? Requirements remain unknown; no qualification or authority is granted.',
                parent=parent):
                return
            if not allowed():
                raise PermissionError
            fresh = read_queue(Path(directory) / 'scout-leads.sqlite3',
                               now=datetime.now(timezone.utc), halt_check=lambda: not allowed())
            updated = stage_scout(current, row, fresh, entity, confirmed=True)
            if not allowed() or vault.load() != current:
                raise PermissionError
            if updated != current:
                vault.save(updated)
            hide_scout()
            render(True)
            feedback.configure(text='Historical candidate retained as pending; no qualification inferred.')
        except (OSError, ValueError, TypeError, KeyError, RecursionError, sqlite3.Error):
            hide_scout()
            feedback.configure(text='Candidate not retained. Check entity ID, archive freshness, capacity and protected storage.')

    def selected(tree, prefix):
        items = tree.selection()
        return items[0][2:] if len(items) == 1 and items[0].startswith(prefix) else None

    def describe(_event=None):
        key = selected(leads, 'o:')
        row = next((r for r in (last or {}).get('opportunities', []) if r['id'] == key), None)
        if row is None:
            lead_detail.configure(text='Select a lead to see its declared requirements.')
        else:
            reqs = '; '.join(' / '.join(r) for r in row['requirements']) or 'None declared; review required unless current review exists.'
            if 'scout' in row:
                pin = row['scout']
                reqs = ('Historical Scout candidate; revalidation required.\n' + pin['source'] +
                        ' · ' + pin['retrieved_at'] + '\nLead: ' + pin['key'] +
                        '\nObservation: ' + pin['observation_sha256'])
                if 'declaration' in row:
                    declaration = row['declaration']
                    reqs += '\nProposed only: ' + '; '.join(' / '.join(key) for key in row['proposed_requirements']) + '\nDeclared source: ' + declaration['source']
                    reqs += '\nNo current owner-reviewed match: ' + ('; '.join(' / '.join(key) for key in row['proposed_uncovered']) or 'None among proposals; issuer verification still required.')
            lead_detail.configure(text=reqs)

    def render(force=False):
        nonlocal last
        if not allowed():
            hide_scout()
        try:
            view = project(vault.load(), today(), halted=halt_check())
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            for tree in (leads, registry):
                tree.delete(*tree.get_children())
            last = None
            feedback.configure(text='Protected licensing record unavailable. No qualification priority granted.')
            describe()
            return
        if view == last and not force:
            return
        old = (leads.selection(), registry.selection())
        for tree in (leads, registry):
            tree.delete(*tree.get_children())
        last = view
        for row in view['opportunities']:
            count = (f'{len(row["proposed_requirements"])} proposed' if 'proposed_requirements' in row
                     else str(len(row['requirements'])))
            leads.insert('', 'end', iid='o:' + row['id'], text=row['title'],
                         values=(_STATUS[row['status']], count))
        for category in view['categories']:
            registry.insert('', 'end', iid='cat:' + category, text=category.replace('-', ' ').title(), open=True)
        requirements = {tuple(key) for row in view['opportunities'] for key in row['requirements']}
        requirements.update(tuple(row['requirement']) for row in view['credentials'])
        demand = {tuple(row['requirement']): row for row in view['proposal_demand']}
        requirements.update(demand)
        def group_order(key):
            summary = demand.get(key, {})
            return (key[0], -summary.get('uncovered_scopes', 0), -summary.get('proposed_scopes', 0), key)
        for category, jurisdiction, qualification in sorted(requirements, key=group_order):
            key = (category, jurisdiction, qualification)
            group = 'q:' + ':'.join(key)
            rows = [row for row in view['credentials'] if row['requirement'] == key]
            summary = demand.get(key)
            status = (f'{summary["proposed_scopes"]} proposed · {summary["uncovered_scopes"]} no match'
                      if summary is not None else ('No credential on file' if not rows else 'See records below'))
            registry.insert('cat:' + category, 'end', iid=group,
                            text=jurisdiction.upper() + ' · ' + qualification.replace('-', ' '), open=True,
                            values=(status, '', ''))
            for row in rows:
                registry.insert(group, 'end', iid='c:' + row['id'], text='Record ' + row['id'],
                                values=(_STATUS[row['status']], row['expires'], row['days_until_recheck']))
        for tree, previous in zip((leads, registry), old):
            if previous and tree.exists(previous[0]):
                tree.selection_set(previous[0])
        priority = sum(row['status'] in ('NO_REVIEWED_REQUIREMENT', 'CURRENT_REVIEWED_LICENSE')
                       for row in view['opportunities'])
        feedback.configure(text=f'{priority} research-priority leads · {len(view["opportunities"])} tracked · '
                                f'{len(view["credentials"])} protected credential records')
        describe()

    def import_file():
        if not allowed():
            feedback.configure(text='Finish the current task or explicitly resume offline before importing.')
            return
        path = filedialog.askopenfilename(parent=parent, title='Select local licensing JSON', filetypes=[('JSON', '*.json')])
        if not path:
            return
        try:
            raw = _read_local(path, MAX_BYTES)
            manifest_digest = sha256(raw).hexdigest()
            incoming = json.loads(raw.decode('utf-8'),
                                  object_pairs_hook=_unique_pairs, parse_constant=_invalid_constant)
            current = vault.load()
            candidate = import_candidates(current, incoming)
            if not messagebox.askyesno('Import protected candidates',
                    'Save candidate metadata locally? New or changed records require review. '
                    'No license or opportunity will be independently verified.', parent=parent):
                return
            if not allowed():
                raise PermissionError
            require_digest(path, MAX_BYTES, manifest_digest)
            if not allowed() or vault.load() != current:
                raise PermissionError
            vault.save(candidate)
            render(True)
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            feedback.configure(text='Import not completed. Check the local JSON schema, vault and runtime state.')

    def declare_selected():
        identifier = selected(leads, 'o:')
        if not identifier or not allowed():
            feedback.configure(text='Select a retained Scout candidate while idle and resumed.')
            return
        try:
            current = vault.load()
            row = next(r for r in current['opportunities'] if r['id'] == identifier)
            if 'scout' not in row:
                raise ValueError
            path = filedialog.askopenfilename(parent=parent, title='Select requirement proposal JSON',
                                              filetypes=[('JSON', '*.json')])
            if not path:
                return
            raw = _read_local(path, MAX_BYTES)
            proposal = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_pairs,
                                  parse_constant=_invalid_constant)
            evidence = filedialog.askopenfilename(parent=parent, title='Select supporting evidence (not copied)')
            if not evidence:
                return
            pin = sha256(_read_local(evidence, MAX_EVIDENCE_BYTES)).hexdigest()

            def prepare():
                fresh = read_queue(Path(directory) / 'scout-leads.sqlite3',
                                   now=datetime.now(timezone.utc), halt_check=lambda: not allowed())
                binding = row['scout']
                match = next(v for v in fresh['candidates'] if
                             (v['source'], v['key']) == (binding['source'], binding['key']))
                return declare_scout(current, identifier, match, fresh, proposal, pin, confirmed=True)

            preview = prepare()
            declared = next(v['declaration'] for v in preview['opportunities'] if v['id'] == identifier)
            scope = '; '.join(' / '.join(v[k] for k in ('category', 'jurisdiction', 'qualification'))
                              for v in declared['requirements'])
            if not allowed() or not messagebox.askyesno('Retain pending requirements',
                    'Entity: ' + row['entity'] + '\nLead: ' + row['title'] +
                    '\nObservation: ' + row['scout']['observation_sha256'] +
                    '\nProposed requirements: ' + scope + '\nSource: ' + declared['source'] +
                    '\n\nRecord these unverified hypotheses against the selected historical observation? '
                    'No issuer authentication, qualification or authority is granted.', parent=parent):
                return
            if not allowed():
                raise PermissionError
            require_digest(path, MAX_BYTES, sha256(raw).hexdigest())
            require_digest(evidence, MAX_EVIDENCE_BYTES, pin)
            updated = prepare()
            if not allowed() or vault.load() != current:
                raise PermissionError
            vault.save(updated)
            render(True)
            feedback.configure(text='Pending requirements retained. Official verification remains required.')
        except (OSError, ValueError, TypeError, KeyError, StopIteration, RecursionError, sqlite3.Error):
            feedback.configure(text='Declaration not saved. Check selected scope, proposal, evidence and archive.')

    def check_retained_archive():
        identifier = selected(leads, 'o:')
        if not identifier or not allowed():
            feedback.configure(text='Select a retained Scout lead while idle and resumed.')
            return
        try:
            current = vault.load()
            result = audit_retained(current, identifier, Path(directory) / 'scout-leads.sqlite3',
                                    now=datetime.now(timezone.utc), halt_check=lambda: not allowed())
            if not allowed() or vault.load() != current or selected(leads, 'o:') != identifier:
                raise PermissionError
            labels = {'ARCHIVE_MATCH': 'Exact historical archive match',
                      'ARCHIVE_CHANGED': 'Archive observation or metadata changed; refresh candidate',
                      'ARCHIVE_NOT_FOUND': 'Retained identity not found in local archive'}
            feedback.configure(text=labels[result['status']] + '\nChecked lead: ' + identifier
                               + '\nHolds: ' + ', '.join(result['blockers'])
                               + '\nLocal history only; no current source or issuer verification.')
        except (OSError, ValueError, TypeError, KeyError, RecursionError, sqlite3.Error):
            feedback.configure(text='Archive check unavailable or paused. No current status or authority inferred.')

    def refresh_retained_archive():
        identifier = selected(leads, 'o:')
        if not identifier or not allowed():
            feedback.configure(text='Select a retained Scout lead while idle and resumed.')
            return
        try:
            current = vault.load()
            path = Path(directory) / 'scout-leads.sqlite3'

            def unchanged():
                return (allowed() and selected(leads, 'o:') == identifier
                        and vault.load() == current)

            def prepare():
                if not unchanged():
                    raise PermissionError
                return prepare_retained_refresh(current, identifier, path,
                    now=datetime.now(timezone.utc), halt_check=lambda: not allowed())

            preview = prepare()
            previous = next(row for row in current['opportunities'] if row['id'] == identifier)
            replacement = next(row for row in preview['opportunities'] if row['id'] == identifier)
            if not unchanged() or not messagebox.askyesno('Refresh exact retained candidate',
                    'Previous: ' + previous['title'] + '\n' + previous['source'] + '\n'
                    + previous['scout']['retrieved_at'] + '\n' + previous['scout']['observation_sha256']
                    + '\n\nNew historical observation: ' + replacement['title'] + '\n'
                    + replacement['source'] + '\n' + replacement['scout']['retrieved_at'] + '\n'
                    + replacement['scout']['observation_sha256']
                    + '\n\nReplace this pending observation and invalidate its old requirement proposal, '
                      'if any? This is local history, not current source or issuer verification.',
                    parent=parent):
                return
            fresh = prepare()
            if fresh != preview or not unchanged():
                raise PermissionError
            vault.save(fresh)
            render(True)
            feedback.configure(text='Newer historical observation retained. Old proposal invalidated; review required.')
        except (OSError, ValueError, TypeError, KeyError, StopIteration, RecursionError, sqlite3.Error):
            feedback.configure(text='Refresh not completed. Select a strictly newer exact archived observation while idle.')

    def confirm(kind, tree, prefix):
        identifier = selected(tree, prefix)
        if not identifier or not allowed():
            feedback.configure(text='Select a record and ensure offline runtime is idle and resumed.')
            return
        try:
            current = vault.load()
            row = next(r for r in current[kind] if r['id'] == identifier)
            if 'scout' in row:
                feedback.configure(text='Historical Scout candidate cannot be confirmed until source and requirements are revalidated.')
                return
            path = filedialog.askopenfilename(parent=parent, title='Select reviewed evidence file (not copied)')
            if not path:
                return
            digest = sha256(_read_local(path, MAX_EVIDENCE_BYTES)).hexdigest()
            if kind == 'credentials':
                scope = (f'Entity: {row["entity"]}\nQualification: {row["jurisdiction"]} / {row["qualification"]}'
                         f'\nValidity: {row["starts"]} to {row["expires"]} (exclusive)\nReference: {row["reference"]}')
            else:
                scope = (f'Entity: {row["entity"]}\nLead: {row["title"]}\nDeclared requirements: '
                         + str(row['requirements']))
            if not messagebox.askyesno('Record manual review', scope + '\nSource: ' + row['source'] +
                    '\n\nConfirm only if you checked the exact subject, scope, current issuer status or legal '
                    'requirements against authoritative evidence. The selected file is hashed, not independently '
                    'authenticated. This is research prioritization, not permission to transact.', parent=parent):
                return
            if not allowed():
                raise PermissionError
            require_digest(path, MAX_EVIDENCE_BYTES, digest)
            if not allowed() or vault.load() != current:
                raise PermissionError
            vault.save(review(current, kind, identifier, today(), digest, confirmed=True))
            render(True)
        except (OSError, ValueError, TypeError, KeyError, StopIteration, RecursionError):
            feedback.configure(text='Review not recorded. Check current scope, validity and protected storage.')

    def estimate_costs():
        if not allowed():
            feedback.configure(text='Cost scenario paused. Resume offline when idle.')
            return
        path = filedialog.askopenfilename(parent=parent, title='Select hypothetical cost scenario JSON',
                                          filetypes=[('JSON', '*.json')])
        if not path:
            return
        try:
            if not allowed():
                raise PermissionError
            raw = _read_local(path, MAX_SCENARIO_BYTES)
            entity, day, result = evaluate_current_scenario(raw, vault.load, today, allowed)
            if not allowed() or today() != day:
                raise PermissionError
            def dollars(cents):
                return '$' + f'{cents // 100:,}.{cents % 100:02d}'
            feedback.configure(text=(
                f'Hypothetical snapshot · {entity} · {day} UTC\n'
                f'{result["scope_count"]} historical proposal scopes; '
                f'{result["already_matched_scopes"]} already matched; '
                f'{result["newly_fully_matched_scopes"]} newly fully matched; '
                f'{result["remaining_unmatched_scopes"]} remaining '
                f'(including {result["partially_matched_scopes"]} partial).\n'
                f'Assumed USD: upfront {dollars(result["upfront_usd_cents"])}; '
                f'annual {dollars(result["annual_usd_cents"])}; '
                f'first year {dollars(result["first_year_usd_cents"])}.\n'
                'Unverified proposals and owner-supplied costs only. No eligibility, revenue or authority. '
                'Refresh to clear; re-run for a new snapshot.'))
        except (OSError, ValueError, TypeError, KeyError, RecursionError, sqlite3.Error):
            feedback.configure(text='Cost scenario not calculated. Check exact entity, proposed gaps, JSON costs and runtime state.')

    def make_inactive():
        identifier = selected(registry, 'c:')
        if not identifier or not allowed(inactive=True):
            feedback.configure(text='Select a credential when the runtime is idle.')
            return
        try:
            current = vault.load()
            if not messagebox.askyesno('Deactivate credential',
                    'Remove this credential from research priority immediately? Its protected record is retained.', parent=parent):
                return
            if not allowed(inactive=True) or vault.load() != current:
                raise PermissionError
            vault.save(deactivate(current, identifier))
            render(True)
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            feedback.configure(text='Deactivation not completed. Check protected storage and retry when idle.')

    def tick():
        nonlocal timer
        render()
        timer = parent.after(60000, tick)

    def cleanup(event):
        if event.widget is parent and timer is not None:
            parent.after_cancel(timer)

    ttk.Button(controls, text='Import candidates', command=import_file).pack(side='left')
    ttk.Button(controls, text='Review selected lead', command=lambda: confirm('opportunities', leads, 'o:')).pack(side='left')
    ttk.Button(controls, text='Refresh', command=lambda: render(True)).pack(side='right')
    ttk.Button(controls, text='Scout queue', command=toggle_scout).pack(side='left')
    ttk.Button(controls, text='Propose requirements', command=declare_selected).pack(side='left')
    ttk.Button(parent, text='Check retained archive', command=check_retained_archive).pack(anchor='w', before=registry_controls)
    ttk.Button(parent, text='Refresh retained archive', command=refresh_retained_archive).pack(anchor='w', before=registry_controls)
    ttk.Button(parent, text='Estimate qualification costs', command=estimate_costs).pack(anchor='w', before=registry_controls)
    scout_tree.bind('<<TreeviewSelect>>', describe_scout)
    ttk.Button(scout_actions, text='Retain selected candidate', command=stage_selected_scout).pack(side='left')
    ttk.Button(registry_controls, text='Confirm selected', command=lambda: confirm('credentials', registry, 'c:')).pack(side='right')
    ttk.Button(registry_controls, text='Deactivate', command=make_inactive).pack(side='right')
    leads.bind('<<TreeviewSelect>>', describe)
    parent.bind('<Map>', lambda event: render() if event.widget is parent else None, add='+')
    parent.bind('<Destroy>', cleanup, add='+')
    tick()
    return lambda: render(True)
