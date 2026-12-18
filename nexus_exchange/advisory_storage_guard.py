"""Local advisory ledger schema boundary for a trusted SQLite connection."""


def require_ledger_table(db, *, reject_triggers=False):
    """Reject shadowing, mutation triggers and ledger foreign keys without DDL.

    Call inside the owner transaction, and before writes. This is a bounded
    schema check, not protection against a malicious database administrator.
    Diagnostic reads can inspect the main table even when triggers or
    foreign keys exist.
    """
    # Virtual tables also report type=table, but have no ordinary b-tree.
    # Deny module-backed storage before any ledger row read or mutation.
    if db.execute("SELECT 1 FROM main.sqlite_master WHERE type='table' AND rootpage>0 "
                  "AND name COLLATE BINARY='advisory_attempts_v1' LIMIT 1").fetchone() is None:
        raise ValueError("advisory ledger schema missing or not an ordinary table")
    if db.execute("SELECT 1 FROM temp.sqlite_master WHERE type IN ('table','view') "
                  "AND name COLLATE NOCASE='advisory_attempts_v1' LIMIT 1").fetchone():
        raise ValueError("unexpected advisory ledger shadow")
    if reject_triggers:
        for schema in ('main', 'temp'):
            if db.execute(f"SELECT 1 FROM {schema}.sqlite_master WHERE type='trigger' "
                          "AND tbl_name COLLATE NOCASE='advisory_attempts_v1' LIMIT 1").fetchone():
                raise ValueError("unexpected advisory ledger trigger")
        # Foreign-key actions can mutate other tables without a user trigger.
        # Main-schema relationships are forbidden in either direction even
        # when PRAGMA foreign_keys is disabled on this connection.
        if db.execute("""SELECT 1 FROM main.sqlite_master AS m
            JOIN pragma_foreign_key_list(m.name, 'main') AS fk
            WHERE m.type='table' AND (
                m.name='advisory_attempts_v1' COLLATE NOCASE OR
                fk."table"='advisory_attempts_v1' COLLATE NOCASE)
            LIMIT 1""").fetchone():
            raise ValueError("unexpected advisory ledger foreign key")


def require_ledger_durability(db):
    """Refuse unsafe write settings without modifying the owner's connection.

    Pathless memory databases are only supported as nondurable test fixtures.
    A disk-backed ledger requires a persistent journal and FULL or EXTRA sync.
    """
    settings = db.execute("""SELECT
        (SELECT synchronous FROM pragma_synchronous('main')) IN (2,3),
        (SELECT journal_mode FROM pragma_journal_mode('main')) IN
            ('delete','truncate','persist','wal') OR (
            (SELECT journal_mode FROM pragma_journal_mode('main'))='memory'
            AND (SELECT file='' FROM pragma_database_list WHERE seq=0 AND name='main')
        )""").fetchone()
    if settings != (1, 1):
        raise PermissionError("unsafe advisory ledger durability settings")
