"""Read-only connection boundary for retained Operator local history.

This prevents main-database writes through these connections, not arbitrary
filesystem access or writes through other connections. It never creates or
repairs an archive, and does not authenticate the records it reads.
"""
from pathlib import Path
import sqlite3

_TABLES = {
    'operator_drafts_v1': ('operator_drafts_v1',),
    'operator_recipients_v1': ('operator_recipients_v1',),
    'operator_threads_v1': ('operator_threads_v1',),
    'sim_invoices_v1': ('sim_invoices_v1', 'sim_receipts_v1'),
    'csv_obligations_v1': ('csv_obligations_v1', 'csv_obligation_notes_v1'),
}


def open_history(path, *, table):
    """Open one existing local history with SQLite read-only enforcement."""
    if type(table) is not str or table not in _TABLES:
        raise ValueError('unsupported Operator history table')
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError('existing Operator history database required')
    db = sqlite3.connect(path.resolve(strict=True).as_uri() + '?mode=ro', uri=True,
                         timeout=5, isolation_level=None)
    try:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA query_only=ON')
        if (db.execute('PRAGMA query_only').fetchone() != (1,)
                or db.execute('PRAGMA trusted_schema').fetchone() != (0,)):
            raise ValueError('read-only history protection unavailable')
        for name in _TABLES[table]:
            rows = db.execute('SELECT type FROM main.sqlite_master WHERE name=? LIMIT 2',
                              (name,)).fetchall()
            if rows != [('table',)]:
                raise ValueError('existing Operator history schema missing or ambiguous')
        return db
    except BaseException:
        db.close()
        raise
