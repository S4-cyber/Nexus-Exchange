"""Bounded local licensing metadata in a distinct current-user DPAPI record."""
from .account_vault import AccountVault
from .licensing import empty, validate


class LicensingVault(AccountVault):
    """Owner-side, single-writer use only; no plaintext fallback or authority."""
    def path(self, kind):
        if kind != 'licensing':
            raise ValueError('Invalid licensing storage scope.')
        return self.directory / 'authority-licensing.dpapi'

    def load(self):
        record = super().load('licensing')
        return empty() if record is None else validate(record)

    def save(self, record):
        super().save('licensing', validate(record))
