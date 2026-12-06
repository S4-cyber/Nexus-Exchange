"""Separate DPAPI record, for an exclusively owned local application directory."""
from .account_vault import AccountVault
from .usaspending_history import append_observation, history_for, validate_history

_KIND = 'scout-usaspending-history-v1'


class _HistoryVault(AccountVault):
    def path(self, kind):
        if kind != _KIND:
            raise ValueError('invalid history storage scope')
        return self.directory / 'scout-usaspending-history.dpapi'


class TransactionHistory:
    """Single writer only; caller must hold exclusive runtime ownership.

    Not wired to runtime or transport. No plaintext fallback, automatic eviction,
    source authenticity, rollback protection or dispatch authority.
    """
    def __init__(self, directory):
        self._vault = _HistoryVault(directory)

    def _load(self):
        state = self._vault.load(_KIND)
        if state is None:
            return dict(format='nexus-usaspending-history-v1', batches=[])
        return validate_history(state)

    def record(self, pages, *, award_id, retrieved_at):
        before = self._load()
        after = append_observation(before, pages, award_id=award_id, retrieved_at=retrieved_at)
        if after != before:
            self._vault.save(_KIND, after)
        return history_for(after, award_id=award_id)

    def read(self, *, award_id):
        return history_for(self._load(), award_id=award_id)
