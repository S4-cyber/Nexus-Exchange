"""Native read-only qualification prioritization and owner-side review controls."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
import stat
from tkinter import ttk, filedialog, messagebox

from .account_vault import _unique_pairs, _invalid_constant
from .licensing import MAX_BYTES, import_candidates, project, review, deactivate
from .licensing_vault import LicensingVault

_STATUS = {
    'NO_REVIEWED_REQUIREMENT': 'Priority · owner reviewed: none required',
    'CURRENT_REVIEWED_LICENSE': 'Priority · current owner-reviewed license',
    'LICENSE_HOLD': 'Hold · missing or inactive qualification',
    'REVIEW_REQUIRED': 'Review required', 'PAUSED': 'Paused · runtime halted',
    'OWNER_REVIEW_CURRENT': 'Current · owner reviewed', 'INACTIVE': 'Inactive',
    'OUTSIDE_VALIDITY': 'Not yet valid / expired',
}


def _read_local(path, limit):
    flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NONBLOCK', 0)
    with os.fdopen(os.open(path, flags), 'rb') as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
            raise ValueError('Invalid selected file.')
        data = handle.read(limit + 1)
        if not 0 < len(data) <= limit or len(data) != info.st_size:
            raise ValueError('Invalid selected file.')
        return data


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
    ttk.Label(parent, text='Licensing & commercial authority',
              font=('Segoe UI', 13, 'bold')).pack(anchor='w')
    ttk.Label(parent, text='Owner-reviewed research priority only. No independent issuer verification or execution authority.',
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

    def today():
        return datetime.now(timezone.utc).date()

    def allowed(*, inactive=False):
        return blocked() is False and (inactive or halt_check() is False)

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
            lead_detail.configure(text=reqs)

    def render(force=False):
        nonlocal last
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
            leads.insert('', 'end', iid='o:' + row['id'], text=row['title'],
                         values=(_STATUS[row['status']], str(len(row['requirements']))))
        for category in view['categories']:
            registry.insert('', 'end', iid='cat:' + category, text=category.replace('-', ' ').title(), open=True)
        requirements = {tuple(key) for row in view['opportunities'] for key in row['requirements']}
        requirements.update(tuple(row['requirement']) for row in view['credentials'])
        for category, jurisdiction, qualification in sorted(requirements):
            key = (category, jurisdiction, qualification)
            group = 'q:' + ':'.join(key)
            rows = [row for row in view['credentials'] if row['requirement'] == key]
            registry.insert('cat:' + category, 'end', iid=group,
                            text=jurisdiction.upper() + ' · ' + qualification.replace('-', ' '), open=True,
                            values=('No credential on file' if not rows else 'See records below', '', ''))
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
            incoming = json.loads(_read_local(path, MAX_BYTES).decode('utf-8'),
                                  object_pairs_hook=_unique_pairs, parse_constant=_invalid_constant)
            current = vault.load()
            candidate = import_candidates(current, incoming)
            if not messagebox.askyesno('Import protected candidates',
                    'Save candidate metadata locally? New or changed records require review. '
                    'No license or opportunity will be independently verified.', parent=parent):
                return
            if not allowed() or vault.load() != current:
                raise PermissionError
            vault.save(candidate)
            render(True)
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            feedback.configure(text='Import not completed. Check the local JSON schema, vault and runtime state.')

    def confirm(kind, tree, prefix):
        identifier = selected(tree, prefix)
        if not identifier or not allowed():
            feedback.configure(text='Select a record and ensure offline runtime is idle and resumed.')
            return
        try:
            current = vault.load()
            row = next(r for r in current[kind] if r['id'] == identifier)
            path = filedialog.askopenfilename(parent=parent, title='Select reviewed evidence file (not copied)')
            if not path:
                return
            digest = sha256(_read_local(path, 8 * 1024 * 1024)).hexdigest()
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
            if not allowed() or vault.load() != current:
                raise PermissionError
            vault.save(review(current, kind, identifier, today(), digest, confirmed=True))
            render(True)
        except (OSError, ValueError, TypeError, KeyError, StopIteration, RecursionError):
            feedback.configure(text='Review not recorded. Check current scope, validity and protected storage.')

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
    ttk.Button(registry_controls, text='Confirm selected', command=lambda: confirm('credentials', registry, 'c:')).pack(side='right')
    ttk.Button(registry_controls, text='Deactivate', command=make_inactive).pack(side='right')
    leads.bind('<<TreeviewSelect>>', describe)
    parent.bind('<Map>', lambda event: render() if event.widget is parent else None, add='+')
    parent.bind('<Destroy>', cleanup, add='+')
    tick()
    return lambda: render(True)
