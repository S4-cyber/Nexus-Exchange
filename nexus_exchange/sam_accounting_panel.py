"""Manual, historical SAM accounting display; no provisioning or dispatch."""
from datetime import datetime, timedelta, timezone
from tkinter import ttk

INITIAL = 'Not inspected. Select Inspect local accounting while idle.'
_SUFFIX = '\nNo external execution or qualification authority.'
UNAVAILABLE = 'Accounting unavailable; review required. No counts inferred.' + _SUFFIX
_OUTER = {'state', 'accounting', 'external_authority', 'dispatch_enabled'}
_FIELDS = {'as_of_utc_seconds', 'reservation_count', 'rolling_24h_count',
           'remaining_history_capacity', 'open_state', 'cooldown_seconds',
           'external_authority'}


def _bounded(value, limit):
    return type(value) is int and 0 <= value <= limit


def _render(view):
    if (type(view) is not dict or set(view) != _OUTER
            or view['external_authority'] is not False or view['dispatch_enabled'] is not False):
        return UNAVAILABLE
    state, row = view['state'], view['accounting']
    if state == 'ABSENT_OR_LOST' and row is None:
        return 'Accounting absent or lost; do not reset or assume first use.' + _SUFFIX
    if state != 'AUTHENTICATED_LOCAL' or type(row) is not dict or set(row) != _FIELDS:
        return UNAVAILABLE
    total, recent = row['reservation_count'], row['rolling_24h_count']
    capacity, opened = row['remaining_history_capacity'], row['open_state']
    cooldown, stamp = row['cooldown_seconds'], row['as_of_utc_seconds']
    # Fixed current ledger presentation contract; changes must be reviewed together.
    if (row['external_authority'] is not False or not _bounded(total, 4096)
            or not _bounded(recent, min(3, total)) or not _bounded(capacity, 4096)
            or total + capacity != 4096 or not _bounded(stamp, 253402300799)
            or opened not in ('NONE', 'RESERVED', 'CLAIMED')):
        return UNAVAILABLE
    if opened == 'NONE':
        if not _bounded(cooldown, 60) or (total == 0 and cooldown != 0):
            return UNAVAILABLE
        wait = f'{cooldown} seconds'
    else:
        if cooldown is not None or total == 0:
            return UNAVAILABLE
        wait = 'unresolved reservation'
    utc = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=stamp)
    return (f'Authenticated local snapshot (not live) · {utc:%Y-%m-%d %H:%M:%S} UTC\n'
            f'Local reservations (24h): {recent} / 3 · history: {total} · free slots: {capacity}\n'
            f'Open state: {opened} · cooldown at inspection: {wait}' + _SUFFIX)


def inspect_text(read, busy):
    """Read only through the owner coordinator; never show raw errors or values."""
    try:
        if busy() is not False:
            return 'Wait until the runtime is idle, then inspect again.' + _SUFFIX
        return _render(read())
    except Exception:
        return UNAVAILABLE


def install(parent, read, busy):
    """No timer, automatic read, resume, recovery, or external action."""
    frame = ttk.LabelFrame(parent, text='SAM registration accounting (local only)')
    frame.pack(fill='x', pady=(6, 4))
    label = ttk.Label(frame, text=INITIAL, wraplength=580, justify='left')
    label.pack(anchor='w', padx=6, pady=4)
    ttk.Button(frame, text='Inspect local accounting',
               command=lambda: label.configure(text=inspect_text(read, busy))).pack(anchor='w', padx=6, pady=(0, 5))
