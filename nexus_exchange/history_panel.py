"""Explicit local transaction-history inspection, without write or dispatch controls."""
from datetime import datetime, timezone
import re
import tkinter as tk
from tkinter import ttk

INITIAL = 'Enter an exact USAspending award ID, then inspect local memory.'
UNAVAILABLE = 'Local history unavailable. Check award ID and idle, resumed runtime; no counts inferred.'
_FLAGS = ('snapshot_verified', 'external_authority', 'execution_eligible')


def _render(view, award_id):
    if (type(view) is not dict or view.get('award_id') != award_id or
            any(view.get(key) is not False for key in _FLAGS)):
        return UNAVAILABLE
    batches, events = view['observations'], view['transactions']
    if (type(batches) is not list or not 0 <= len(batches) <= 32 or
            type(events) is not list or len(events) > 2400):
        return UNAVAILABLE
    counts, previous = {}, None
    for row in batches:
        pin, count, stamp = row['batch_sha256'], row['transaction_count'], row['retrieved_at']
        dt = datetime.fromisoformat(stamp)
        if (row['award_id'] != award_id or not re.fullmatch(r'[0-9a-f]{64}', pin) or
                pin in counts or type(count) is not int or not 0 <= count <= 75 or
                dt.tzinfo is None or dt.astimezone(timezone.utc).isoformat() != stamp or
                (previous is not None and dt <= previous) or
                row['coverage'] not in ('pagination_terminated', 'page_cap_reached')):
            return UNAVAILABLE
        counts[pin] = count
        previous = dt
    actual = dict.fromkeys(counts, 0)
    negative, unknown = 0, 0
    latest = batches[-1]['batch_sha256'] if batches else None
    for event in events:
        pin, amount = event['batch_sha256'], event['obligation_cents']
        if (event['award_id'] != award_id or pin not in actual or
                (amount is not None and (type(amount) is not int or abs(amount) > 99999999999999999))):
            return UNAVAILABLE
        actual[pin] += 1
        if pin == latest:
            negative += int(amount is not None and amount < 0)
            unknown += int(amount is None)
    if actual != counts:
        return UNAVAILABLE
    if not batches:
        return 'No retained observations for this award. Not evidence of absence at source.'
    coverage = 'page cap reached' if batches[-1]['coverage'] == 'page_cap_reached' else 'pagination ended'
    summary = (f'Local history (not live) · {len(batches)} retained batches\n'
            f'Latest retrieval: {previous:%Y-%m-%d %H:%M:%S} UTC · {coverage}\n'
            f'Latest batch: {counts[latest]} transactions · {negative} negative · {unknown} unknown\n'
            'Observations may repeat or omit transactions. No complete snapshot, revenue or authority inferred.')


    if len(batches) < 2:
        return summary
    from .usaspending_history import compare_retained_observations
    try:
        comparison = compare_retained_observations(view, award_id=award_id)
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        return summary + '\nComparison unavailable: exact retained batch validation required.'
    prior_coverage = ('page cap reached' if comparison['previous_coverage'] == 'page_cap_reached'
                      else 'pagination ended')
    return (summary + f"\nCompared with retained batch {comparison['previous_retrieved_at']} ({prior_coverage}): "
            f"{comparison['only_latest']} only latest · {comparison['only_previous']} only previous · "
            f"{comparison['revised']} revised · {comparison['unchanged']} unchanged.\n"
            f"Matched obligation changes: {comparison['obligation_increased']} increased · "
            f"{comparison['obligation_decreased']} decreased · {comparison['obligation_unknown_transition']} unknown transitions. "
            "Retained observations only; not proof of new or deleted transactions.")


def inspect_text(read, busy, award_id):
    try:
        if (type(award_id) is not str or not re.fullmatch(r'CONT_AWD_[A-Za-z0-9_-]{1,240}', award_id)
                or busy() is not False):
            return UNAVAILABLE
        result = _render(read(award_id=award_id, confirmed=True), award_id)
        return result if busy() is False else UNAVAILABLE
    except Exception:
        return UNAVAILABLE


def install(parent, read, busy, *, preview_retention=None, apply_retention=None):
    frame = ttk.LabelFrame(parent, text='Scout transaction memory (local only)')
    frame.pack(fill='x', pady=(6, 4))
    award = tk.StringVar(master=frame)
    ttk.Entry(frame, textvariable=award, width=48).pack(anchor='w', fill='x', padx=6, pady=4)
    label = ttk.Label(frame, text=INITIAL, wraplength=580, justify='left')
    label.pack(anchor='w', padx=6, pady=4)
    blocked = None
    generation = 0
    inspecting = False

    def clear_history(*args):
        nonlocal generation
        generation += 1
        label.configure(text=UNAVAILABLE if blocked is not False else INITIAL)

    def inspect_click():
        nonlocal inspecting
        if inspecting:
            clear_history()
            return
        inspecting = True
        try:
            token = generation
            if not sync_admission() or generation != token:
                return
            selected = award.get()
            result = inspect_text(read, busy, selected)
            if sync_admission() and generation == token and award.get() == selected:
                label.configure(text=result)
        finally:
            inspecting = False

    award.trace_add('write', clear_history)
    inspect = ttk.Button(frame, text='Inspect selected local award', command=inspect_click)
    inspect.pack(anchor='w', padx=6, pady=(0, 5))
    retention_admission = None
    if preview_retention is not None and apply_retention is not None:
        from .retention_panel import install_retention
        retention_admission = install_retention(frame, award, preview_retention, apply_retention,
                                                busy, clear_history)

    def sync_admission():
        """Owner-thread UI refresh only: no automatic history or retention calls."""
        nonlocal blocked
        try:
            denied = busy() is not False
        except Exception:
            denied = True
        if denied != blocked:
            blocked = denied
            clear_history()
            inspect.configure(state='disabled' if blocked else 'normal')
            if retention_admission is not None:
                retention_admission(blocked)
        return not blocked

    sync_admission()
    return sync_admission
