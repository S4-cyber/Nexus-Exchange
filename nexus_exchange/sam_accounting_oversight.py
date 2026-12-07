"""Local accounting oversight only; never provision, repair or dispatch."""
from pathlib import Path
import stat


def _present(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def _member_snapshot(path):
    """Observe ordinary single-link files without opening or following them."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError('SAM_ACCOUNTING_MEMBER_INVALID')
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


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
        ledger_path = budget.path
        sidecars = tuple(Path(str(ledger_path) + suffix)
                         for suffix in ('-journal', '-wal', '-shm'))
        before = (_member_snapshot(key_path), _member_snapshot(ledger_path))
        if any(_present(path) for path in sidecars):
            return report('REVIEW_REQUIRED')
        if before == (None, None):
            return report('ABSENT_OR_LOST')
        if None in before:
            return report('REVIEW_REQUIRED')
        accounting = budget.inspect(now)
        after = (_member_snapshot(key_path), _member_snapshot(ledger_path))
        if (budget.path != ledger_path or before != after
                or any(_present(path) for path in sidecars)):
            return report('REVIEW_REQUIRED')
        return report('AUTHENTICATED_LOCAL', accounting)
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
