"""Local accounting oversight only; never provision, repair or dispatch."""
from pathlib import Path


def _present(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def inspect_accounting(budget, key_path, *, now):
    """Trusted owner coordinator supplies the canonical sealed budget and key.

    An absent pair may have been lost; do not infer first use. Existing SQLite
    sidecars require review rather than implicit recovery. This preflight is
    not a defense against concurrent non-cooperating local file changes.
    """
    def report(state, accounting=None):
        return dict(state=state, accounting=accounting,
                    external_authority=False, dispatch_enabled=False)

    try:
        key = _present(key_path)
        ledger = _present(budget.path)
        if any(_present(Path(str(budget.path) + suffix))
               for suffix in ('-journal', '-wal', '-shm')):
            return report('REVIEW_REQUIRED')
        if not key and not ledger:
            return report('ABSENT_OR_LOST')
        if not key or not ledger:
            return report('REVIEW_REQUIRED')
        return report('AUTHENTICATED_LOCAL', budget.inspect(now))
    except (OSError, ValueError):
        return report('REVIEW_REQUIRED')
