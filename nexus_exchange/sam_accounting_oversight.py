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


def permits_offline_resume(report):
    """A local-only hold check, never SAM authorization or proof of worker exit.

    A wholly absent pair must not block a fresh offline installation, but does
    not prove that a prior pair was never lost. Any observed incomplete,
    unauthenticated or open accounting state blocks even local resume.
    """
    if (type(report) is not dict
            or set(report) != {'state', 'accounting', 'external_authority', 'dispatch_enabled'}
            or report['external_authority'] is not False
            or report['dispatch_enabled'] is not False
            or type(report['state']) is not str):
        return False
    state, accounting = report['state'], report['accounting']
    if state == 'ABSENT_OR_LOST':
        return accounting is None
    return (state == 'AUTHENTICATED_LOCAL' and type(accounting) is dict
            and accounting.get('external_authority') is False
            and type(accounting.get('open_state')) is str
            and accounting['open_state'] == 'NONE')
