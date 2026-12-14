"""Native source tile reflow; preserves widget identity and action bindings."""


def column_count(width, minimum, tiles):
    """Fit up to three equal columns using the widest requested tile."""
    if not tiles:
        return 0
    return min(3, tiles, max(1, width // max(1, minimum)))


class AdaptiveTileGrid:
    def __init__(self, frame, buttons):
        self.frame = frame
        self.buttons = tuple(buttons)
        self.columns = None
        self._place(min(3, len(self.buttons)))
        frame.bind('<Configure>', self._resize, add='+')

    def _place(self, columns):
        if columns == self.columns:
            return
        self.columns = columns
        for index in range(3):
            active = index < columns
            self.frame.columnconfigure(index, weight=int(active),
                                       uniform='sources' if active else '')
        for index, button in enumerate(self.buttons):
            row, col = divmod(index, columns)
            button.grid(row=row, column=col, sticky='ew', padx=2, pady=2)

    def _resize(self, event):
        self.refresh(event.width)

    def refresh(self, width=None):
        if width is None:
            width = self.frame.winfo_width()
        if width <= 1 or not self.buttons:
            return
        minimum = max(button.winfo_reqwidth() for button in self.buttons) + 4
        self._place(column_count(width, minimum, len(self.buttons)))
