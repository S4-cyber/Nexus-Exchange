"""Read-only presentation of a validated, bounded Operator history page."""


def history_values(result):
    """Count displayed rows, not the full archive or any executable work."""
    try:
        rows = result['rows']
        truncated = result['truncated']
        if type(rows) is not list or len(rows) > 100 or type(truncated) is not bool:
            raise ValueError('invalid Operator history page')
        seen = set()
        acknowledged = legacy = 0
        for record in rows:
            key = record['draft']['draft_id']
            ack = record['acknowledged_at']
            pinned = record['supplier_scope_pinned']
            expected = 'DRAFT_ONLY' if ack is None else 'LOCALLY_ACKNOWLEDGED_DRAFT_ONLY'
            if (type(key) is not str or not key or key in seen
                    or (ack is not None and (type(ack) is not str or not ack))
                    or type(pinned) is not bool or record['state'] != expected):
                raise ValueError('duplicate or inconsistent Operator history row')
            seen.add(key)
            acknowledged += int(ack is not None)
            legacy += int(not pinned)
        return (str(len(rows)) + (' (limited)' if truncated else ''),
                str(len(rows)-acknowledged), str(acknowledged), str(legacy))
    except (KeyError, TypeError) as exc:
        raise ValueError('invalid Operator history fields') from exc


class OperatorOverview:
    """Native read-only summary; never performs I/O or enables actions."""
    def __init__(self, parent, *, before):
        from tkinter import ttk
        self.before = before
        self.frame = ttk.Frame(parent)
        self.values = []
        for i, heading in enumerate(('Saved drafts shown', 'Not locally acknowledged',
                                     'Locally acknowledged', 'Unpinned legacy (subset)')):
            card = ttk.LabelFrame(self.frame, text=heading, padding=(6, 3))
            card.grid(row=i // 2, column=i % 2, sticky='nsew', padx=3, pady=2)
            label = ttk.Label(card, text='', style='Section.TLabel')
            label.pack(anchor='w')
            self.values.append(label)
        for i in range(2):
            self.frame.columnconfigure(i, weight=1, uniform='operator-overview')

    def clear(self):
        self.frame.pack_forget()
        for label in self.values:
            label.configure(text='')

    def display(self, result):
        self.clear()
        values = history_values(result)
        for label, value in zip(self.values, values):
            label.configure(text=value)
        self.frame.pack(before=self.before, fill='x', padx=5, pady=(2, 0))
