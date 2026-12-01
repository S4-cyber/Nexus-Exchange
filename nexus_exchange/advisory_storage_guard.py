"""Local advisory ledger schema boundary for a trusted SQLite connection."""


def require_ledger_table(db, *, reject_triggers=False):
    """Reject shadowing, mutation triggers and ledger foreign keys without DDL.

    Call inside the owner transaction, and before writes. This is a bounded
    schema check, not protection against a malicious database administrator.
    Diagnostic reads can inspect the main table even when triggers or
    foreign keys exist.
    """
    if db.execute("SELECT 1 FROM main.sqlite_master WHERE type='table' "
                  "AND name COLLATE BINARY='advisory_attempts_v1' LIMIT 1").fetchone() is None:
        raise ValueError("advisory ledger schema missing")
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
