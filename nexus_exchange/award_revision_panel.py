"""Explicit, reference-only award revision display for a fixed Council plan."""
from datetime import datetime, timezone
import re
import tkinter as tk
from tkinter import ttk

from .usaspending_transactions import _digest, PAGE_SIZE, MAX_PAGES

INITIAL = 'Enter the exact USAspending award ID for this saved plan. Inspect local history only.'
UNAVAILABLE = 'Award context unavailable. Check plan, award and idle runtime; no findings inferred.'
_HASH = r'[0-9a-f]{64}'
_AWARD = r'CONT_AWD_[A-Za-z0-9_-]{1,240}'
_PINS = ('original_snapshot_sha256', 'current_snapshot_sha256', 'current_scope_sha256',
         'history_sha256', 'context_sha256')
_FLAGS = ('history_used_for_scoring', 'current_decision', 'independently_verified',
          'external_authority', 'dispatch_enabled', 'execution_eligible', 'release_eligible')
_BATCH_PINS = ('previous_batch_sha256', 'latest_batch_sha256')
_TIMES = ('previous_retrieved_at', 'latest_retrieved_at')
_COVERAGE = ('previous_coverage', 'latest_coverage')
_COUNTS = ('only_previous', 'only_latest', 'revised', 'unchanged', 'obligation_increased',
           'obligation_decreased', 'obligation_unknown_transition')
_COMPARISON_FLAGS = ('snapshot_verified', 'external_authority', 'execution_eligible')


def _matches(value, pattern):
    return type(value) is str and re.fullmatch(pattern, value) is not None


def revision_text(value, plan_id, award_id):
    """Check exact scope, bounded schema and consistency; never authenticate source data."""
    if (not _matches(plan_id, _HASH) or not _matches(award_id, _AWARD)
            or type(value) is not dict or set(value) != {
                'format', 'plan_id', 'comparison', 'historical_only', 'current_status', *_PINS, *_FLAGS}
            or value['format'] != 'nexus-council-award-revision-context-v1'
            or value['plan_id'] != plan_id or value['historical_only'] is not True
            or value['current_status'] != 'NOT_REVALIDATED'
            or any(value[k] is not False for k in _FLAGS)
            or any(not _matches(value[k], _HASH) for k in _PINS)):
        raise ValueError('invalid Council history context')
    c = value['comparison']
    cap = PAGE_SIZE * MAX_PAGES
    if (type(c) is not dict or set(c) != {'award_id', *_BATCH_PINS, *_TIMES, *_COVERAGE,
                                         *_COUNTS, *_COMPARISON_FLAGS}
            or c['award_id'] != award_id or any(c[k] is not False for k in _COMPARISON_FLAGS)
            or any(not _matches(c[k], _HASH) for k in _BATCH_PINS)
            or c[_BATCH_PINS[0]] == c[_BATCH_PINS[1]]
            or any(c[k] not in ('pagination_terminated', 'page_cap_reached') for k in _COVERAGE)
            or any(type(c[k]) is not int or not 0 <= c[k] <= cap for k in _COUNTS)
            or any(c[k]+c['revised']+c['unchanged'] > cap for k in ('only_previous','only_latest'))
            or sum(c[k] for k in _COUNTS[4:]) > c['revised']):
        raise ValueError('invalid bounded comparison')
    dates = []
    for key in _TIMES:
        raw = c[key]
        if type(raw) is not str or len(raw) > 32:
            raise ValueError('invalid retrieval time')
        stamp = datetime.fromisoformat(raw)
        if stamp.tzinfo is None or stamp.astimezone(timezone.utc).isoformat() != raw:
            raise ValueError('invalid UTC retrieval time')
        dates.append(stamp)
    if dates[0] >= dates[1] or _digest({k:v for k,v in value.items() if k != 'context_sha256'}) != value['context_sha256']:
        raise ValueError('invalid context chronology or fingerprint')
    return ('HISTORICAL ONLY — reference, not current Council decision or verified facts.\n'
            f'Previous retrieval: {c[_TIMES[0]]} ({c[_COVERAGE[0]]})\n'
            f'Latest retrieval: {c[_TIMES[1]]} ({c[_COVERAGE[1]]})\n'
            f"{c['only_previous']} only previous · {c['only_latest']} only latest · "
            f"{c['revised']} revised · {c['unchanged']} unchanged\n"
            f"Matched obligation changes: {c['obligation_increased']} increased · "
            f"{c['obligation_decreased']} decreased · {c['obligation_unknown_transition']} unknown transitions.\n"
            'Retained observations only, not proof of creation, deletion, revenue or authority.\n'
            f'Previous batch: {c[_BATCH_PINS[0]]}\nLatest batch: {c[_BATCH_PINS[1]]}\n'
            f"Context fingerprint: {value['context_sha256']}")


def install(parent, plan_id, action, blocked_check):
    """No automatic read; caller's existing owner-thread monitor refreshes admission."""
    frame = ttk.LabelFrame(parent, text='Retained award revision evidence (local only)')
    frame.pack(fill='x', padx=8, pady=6)
    ttk.Label(frame, text='Exact award ID (USAspending)').pack(anchor='w', padx=6)
    award = tk.StringVar(master=frame)
    ttk.Entry(frame, textvariable=award, width=48).pack(fill='x', padx=6, pady=4)
    label = ttk.Label(frame, text=INITIAL, wraplength=720, justify='left')
    label.pack(anchor='w', padx=6, pady=4)
    blocked, generation, inspecting = None, 0, False

    def clear(*args):
        nonlocal generation
        generation += 1
        label.configure(text=UNAVAILABLE if blocked is not False else INITIAL)

    def sync():
        nonlocal blocked
        try:
            denied = blocked_check() is not False
        except Exception:
            denied = True
        if denied != blocked:
            blocked = denied
            clear()
            button.configure(state='disabled' if denied else 'normal')
        return not denied

    def inspect():
        nonlocal inspecting
        if inspecting:
            clear()
            return
        inspecting = True
        try:
            clear()
            token = generation
            if not sync() or token != generation:
                return
            selected = award.get()
            if not _matches(selected, _AWARD):
                label.configure(text=UNAVAILABLE)
                return
            try:
                result = revision_text(action('award_revision_context', plan_id, award_id=selected,
                                              confirmed=True), plan_id, selected)
            except Exception:
                result = UNAVAILABLE
            if sync() and generation == token and award.get() == selected:
                label.configure(text=result)
        finally:
            inspecting = False

    award.trace_add('write', clear)
    button = ttk.Button(frame, text='Inspect retained award evidence', command=inspect)
    button.pack(anchor='w', padx=6, pady=4)
    sync()
    return sync
