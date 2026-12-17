"""Explicit source selection for historical Matrix navigation, not authority."""
from dataclasses import dataclass


@dataclass(frozen=True)
class SourceScope:
    sources: tuple
    locked: str | None = None

    def __post_init__(self):
        if self.locked is not None and (type(self.locked) is not str or self.locked not in self.sources):
            raise ValueError('Unsupported Scout source')

    @property
    def choices(self):
        return ('All', *self.sources) if self.locked is None else (self.locked,)

    @property
    def initial(self):
        return self.choices[0]

    def resolve(self, selection):
        if type(selection) is not str or selection not in self.choices:
            raise ValueError('Matrix source selection outside scope')
        return None if selection == 'All' else selection

    def label(self, selection):
        source = self.resolve(selection)
        return 'All sources' if source is None else 'Source: ' + source

    def check_rows(self, selection, rows):
        source = self.resolve(selection)
        for row in rows:
            if type(row) is not dict or type(row.get('context')) is not dict:
                raise ValueError('Invalid ranking row')
            actual = row.get('source')
            if (type(actual) is not str or actual not in self.sources
                    or row['context'].get('source') != actual
                    or (source is not None and actual != source)):
                raise ValueError('Ranking row outside source scope')
