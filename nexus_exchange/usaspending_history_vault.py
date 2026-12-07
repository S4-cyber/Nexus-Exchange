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

    Runtime callers provide a trusted raising permit callback. Low-level fixture
    callers remain responsible for exclusivity. No plaintext fallback, automatic
    eviction, source authenticity, rollback protection or dispatch authority.
    """
    def __init__(self, directory, *, permit=None):
        if permit is not None and not callable(permit):
            raise ValueError("invalid history permit")
        self._permit = permit if permit is not None else lambda: None
        self._vault = _HistoryVault(directory)

    def _load(self):
        state = self._vault.load(_KIND)
        if state is None:
            return dict(format='nexus-usaspending-history-v1', batches=[])
        return validate_history(state)

    def record(self, pages, *, award_id, retrieved_at):
        self._permit()
        before = self._load()
        after = append_observation(before, pages, award_id=award_id, retrieved_at=retrieved_at)
        report = history_for(after, award_id=award_id)
        self._permit()
        if after != before:
            # An already-started atomic save may finish during a cooperative halt.
            self._vault.save(_KIND, after)
        return report

    def read(self, *, award_id):
        self._permit()
        state = self._load()
        self._permit()
        report = history_for(state, award_id=award_id)
        self._permit()
        return report
