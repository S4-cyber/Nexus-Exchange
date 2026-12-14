"""Read-only projection of a previously validated local correspondence thread.

Counts are historical declarations, not delivery, authentication or permission.
The controller must still validate the complete thread and its scope first.
"""


def thread_values(thread):
    if thread is None:
        return ('No saved thread', '—', '—', '—')
    try:
        if type(thread) is not dict or any(thread.get(key) is not False for key in
                ('delivery_verified', 'reply_authenticated', 'commitment_enabled')):
            raise ValueError('invalid local thread authority')
        events = thread['events']
        if type(events) is not list or len(events) > 32:
            raise ValueError('invalid local thread capacity')
        replies = followups = latest_reply = latest_followup = 0
        for index, event in enumerate(events, 1):
            if type(event) is not dict or type(event['sequence']) is not int or event['sequence'] != index:
                raise ValueError('invalid local event sequence')
            kind = event['kind']
            if type(kind) is not str or kind not in ('SIMULATED_REPLY', 'LOCAL_EVIDENCE_DECLARATION', 'LOCAL_FOLLOWUP_DRAFT'):
                raise ValueError('invalid local event kind')
            if kind == 'SIMULATED_REPLY':
                replies += 1
                latest_reply = index
            elif kind == 'LOCAL_FOLLOWUP_DRAFT':
                followups += 1
                latest_followup = index
        status = ('No simulated reply' if not latest_reply else
                  'Follow-up recorded after latest reply' if latest_followup > latest_reply else
                  'Latest reply has no recorded follow-up')
        count = '32 / 32' if len(events) == 32 else str(len(events))
        return (count, str(replies), str(followups), status)
    except (KeyError, TypeError) as exc:
        raise ValueError('invalid local thread fields') from exc


class ThreadOverview:
    """Native compact cards; no I/O, event recording or action dispatch."""
    def __init__(self, parent, *, before):
        from tkinter import ttk
        self.before = before
        self.frame = ttk.Frame(parent)
        self.values = []
        for i, heading in enumerate(('Local events', 'Simulated replies',
                                     'Local follow-up records', 'Historical follow-up status')):
            card = ttk.LabelFrame(self.frame, text=heading, padding=(6, 3))
            card.grid(row=i // 2, column=i % 2, sticky='nsew', padx=3, pady=2)
            label = ttk.Label(card, text='', style='Section.TLabel', wraplength=220, justify='left')
            label.pack(anchor='w')
            self.values.append(label)
        for i in range(2):
            self.frame.columnconfigure(i, weight=1, uniform='thread-overview')

    def clear(self):
        self.frame.pack_forget()
        for label in self.values:
            label.configure(text='')

    def display(self, thread):
        self.clear()
        for label, value in zip(self.values, thread_values(thread)):
            label.configure(text=value)
        self.frame.pack(before=self.before, fill='x', padx=5, pady=(2, 0))
