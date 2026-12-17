"""Explicit local retention selection; no automatic deletion or retries."""
from datetime import datetime, timezone
import re
import tkinter as tk
from tkinter import ttk

UNAVAILABLE = 'Retention unavailable. Inspect the scope and request a new preview.'
APPLY_UNCERTAIN = 'Retention result unconfirmed. Reinspect local history before another preview.'
INITIAL = 'Enter a UTC retrieval cutoff (YYYY-MM-DDTHH:MM:SS+00:00). Latest batch is retained.'
_HASH = re.compile(r'[0-9a-f]{64}')


def _scope(award, before):
    return (type(award) is str and re.fullmatch(r'CONT_AWD_[A-Za-z0-9_-]{1,240}', award)
            and type(before) is str and len(before) <= 32
            and datetime.fromisoformat(before).astimezone(timezone.utc).isoformat() == before
            and before.endswith('+00:00'))


def _pin(value):
    return type(value) is str and _HASH.fullmatch(value) is not None


def _flags(row):
    return (type(row) is dict and row.get('external_authority') is False
            and row.get('execution_eligible') is False)


class RetentionSelection:
    def __init__(self, preview, apply, blocked):
        self._preview, self._apply, self._blocked = preview, apply, blocked
        self._generation = 0
        self._active = False
        self.reset()

    def reset(self):
        self._generation += 1
        self._pending = None

    @property
    def ready(self):
        return self._pending is not None

    def preview(self, award, before):
        self.reset()
        if self._active:
            return UNAVAILABLE
        self._active = True
        try:
            return self._preview_once(award, before, self._generation)
        finally:
            self._active = False

    def _preview_once(self, award, before, generation):
        try:
            if (not _scope(award, before) or self._blocked() is not False
                    or generation != self._generation):
                return UNAVAILABLE
            row = self._preview(award_id=award, before=before, confirmed=True)
            if (not _flags(row) or row.get('format') != 'nexus-history-retention-v1'
                    or row.get('award_id') != award or row.get('before') != before
                    or not _pin(row.get('plan_sha256')) or not _pin(row.get('state_sha256'))):
                return UNAVAILABLE
            remove, retained, pins = row['remove_count'], row['retained_scope_count'], row['remove_batch_sha256']
            if (type(remove) is not int or type(retained) is not int
                    or not 0 <= remove <= 31 or not 0 <= retained <= 32
                    or remove + retained > 32 or (remove and not retained)
                    or type(pins) is not list or len(pins) != remove
                    or not all(_pin(p) for p in pins) or len(set(pins)) != remove
                    or self._blocked() is not False
                    or generation != self._generation):
                return UNAVAILABLE
            if not remove:
                return 'No qualifying older batches. Nothing to remove.'
            self._pending = (award, before, row['plan_sha256'], remove)
            return (f'Remove {remove} older batches; retain {retained} for this award. '
                    'Historical transactions may be lost. Not secure erasure or backup deletion.')
        except Exception:
            return UNAVAILABLE

    def apply(self, award, before, confirmed):
        pending = self._pending
        self.reset()  # Consume even on refusal or ambiguous outcome; never retry.
        if self._active:
            return UNAVAILABLE
        self._active = True
        try:
            return self._apply_once(award, before, confirmed, pending, self._generation)
        finally:
            self._active = False

    def _apply_once(self, award, before, confirmed, pending, generation):
        try:
            if (confirmed is not True or pending is None or (award, before) != pending[:2]
                    or self._blocked() is not False
                    or generation != self._generation):
                return UNAVAILABLE
        except Exception:
            return UNAVAILABLE
        try:
            row = self._apply(award_id=award, before=before,
                              expected_plan_sha256=pending[2], confirmed=True)
            if (generation != self._generation or not _flags(row) or row.get('award_id') != award
                    or type(row.get('removed_count')) is not int or row['removed_count'] != pending[3]):
                return APPLY_UNCERTAIN
            return f'Removed {pending[3]} older local batches. Reinspect local history.'
        except Exception:
            return APPLY_UNCERTAIN


def install_retention(parent, award, preview, apply, blocked, clear_history):
    selection = RetentionSelection(preview, apply, blocked)
    cutoff = tk.StringVar(master=parent)
    confirmed = tk.BooleanVar(master=parent, value=False)
    ttk.Label(parent, text='Optional local retention (older batches only)').pack(anchor='w', padx=6)
    ttk.Entry(parent, textvariable=cutoff, width=36).pack(anchor='w', padx=6, pady=2)
    result = ttk.Label(parent, text=INITIAL, wraplength=580, justify='left')
    result.pack(anchor='w', padx=6, pady=2)
    check = ttk.Checkbutton(parent, variable=confirmed, text='I confirm removal of the previewed batches', state='disabled')
    check.pack(anchor='w', padx=6)
    actions = ttk.Frame(parent)
    actions.pack(anchor='w', padx=6, pady=(2, 5))
    admission_blocked = False
    def refresh():
        check.configure(state='normal' if selection.ready else 'disabled')
        remove.configure(state='normal' if selection.ready and confirmed.get() else 'disabled')
    def reset(*args):
        selection.reset()
        confirmed.set(False)
        result.configure(text=UNAVAILABLE if admission_blocked else INITIAL)
        refresh()
    def preview_click():
        confirmed.set(False)
        result.configure(text=selection.preview(award.get(), cutoff.get()))
        refresh()
    def apply_click():
        # Clear cached summary even if the write outcome is uncertain.
        clear_history()
        result.configure(text=selection.apply(award.get(), cutoff.get(), confirmed.get()))
        confirmed.set(False)
        refresh()
    preview_button = ttk.Button(actions, text='Preview retention', command=preview_click)
    preview_button.pack(side='left')
    remove = ttk.Button(actions, text='Remove previewed batches', command=apply_click, state='disabled')
    remove.pack(side='left', padx=5)
    check.configure(command=refresh)
    award.trace_add('write', reset)
    cutoff.trace_add('write', reset)

    def sync_admission(denied):
        nonlocal admission_blocked
        denied = denied is not False
        if denied != admission_blocked:
            admission_blocked = denied
            reset()
            preview_button.configure(state='disabled' if denied else 'normal')

    return sync_admission
