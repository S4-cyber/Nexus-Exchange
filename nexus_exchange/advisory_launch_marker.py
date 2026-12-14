"""Private owner-held durable interlock; not process-tree containment."""
from contextlib import contextmanager
import re


def _validate(token):
    if type(token) is not str or re.fullmatch(r"[0-9a-f]{64}", token) is None:
        raise ValueError("invalid advisory launch reservation")
    return token


def _autocommit(db):
    if db.isolation_level is not None or db.in_transaction:
        raise PermissionError("durable advisory marker requires autocommit")


def _require_durability(db):
    # FULL/EXTRA synchronization and a persistent rollback journal or WAL
    # are required for disk-backed reservations. The MEMORY exception is
    # only for pathless SQLite fixtures, which provide no crash durability.
    # Project numeric metadata so custom text decoders never see file paths.
    settings = db.execute("""SELECT
        (SELECT synchronous FROM pragma_synchronous('main')) IN (2,3),
        (SELECT journal_mode FROM pragma_journal_mode('main')) IN
            ('delete','truncate','persist','wal') OR (
            (SELECT journal_mode FROM pragma_journal_mode('main'))='memory'
            AND (SELECT file='' FROM pragma_database_list WHERE seq=0 AND name='main')
        )""").fetchone()
    if settings != (1, 1):
        raise PermissionError("unsafe advisory marker durability settings")


def initialize(db):
    _autocommit(db)
    db.execute("PRAGMA main.synchronous=FULL")
    # Schema creation and verification must be atomic, including a rejected
    # legacy schema with an existing foreign key into the absent marker.
    with _immediate_transaction(db):
        _require_durability(db)
        db.execute("""CREATE TABLE IF NOT EXISTS main.advisory_launch_v1 (
            slot INTEGER PRIMARY KEY CHECK(slot=1), reservation_id TEXT NOT NULL)""")
        validate_snapshot(db)


def _read(db):
    # Bound corrupted fields before materialization. Return bytes to avoid
    # SQLite's implicit UTF-8 decoding of malformed stored text.
    rows = db.execute("""SELECT
        CASE WHEN typeof(slot)='integer' AND slot=1 THEN 1 END,
        CASE WHEN typeof(reservation_id)='text'
             AND length(CAST(reservation_id AS BLOB))=64
             THEN CAST(reservation_id AS BLOB) END
        FROM main.advisory_launch_v1 LIMIT 2""").fetchall()
    if not rows:
        return None
    if len(rows) != 1 or rows[0][0] != 1:
        raise ValueError("invalid advisory launch marker cardinality")
    raw = rows[0][1]
    if type(raw) is not bytes:
        raise ValueError("invalid advisory launch reservation")
    try:
        token = raw.decode("ascii")
    except UnicodeDecodeError:
        raise ValueError("invalid advisory launch reservation") from None
    return _validate(token)


def pending(db):
    return _read(db) is not None



def _schema_present(db):
    # Inspect the durable database explicitly, never a TEMP shadow table.
    schema = db.execute("SELECT type='table' FROM main.sqlite_master WHERE name=? COLLATE NOCASE",
                        ("advisory_launch_v1",)).fetchone()
    if schema is None:
        return False
    # Return only numeric metadata to preserve bounded token decoding even
    # when the connection has a custom text_factory.
    columns = db.execute("""SELECT COUNT(*), SUM(CASE
        WHEN cid=0 AND name='slot' AND type='INTEGER' AND "notnull"=0
             AND dflt_value IS NULL AND pk=1 AND hidden=0 THEN 1
        WHEN cid=1 AND name='reservation_id' AND type='TEXT' AND "notnull"=1
             AND dflt_value IS NULL AND pk=0 AND hidden=0 THEN 1
        ELSE 0 END) FROM pragma_table_xinfo('advisory_launch_v1','main')""").fetchone()
    if schema != (1,) or columns != (2, 2):
        raise ValueError("invalid advisory launch schema")
    # TEMP triggers can target a durable main table as well.
    for catalog in ("main.sqlite_master", "temp.sqlite_master"):
        if db.execute(f"SELECT 1 FROM {catalog} WHERE type='trigger' "
                      "AND tbl_name='advisory_launch_v1' COLLATE NOCASE LIMIT 1").fetchone():
            raise ValueError("unexpected advisory launch trigger")
    # SQLite may apply foreign-key actions without a user-defined trigger.
    # The marker is a private interlock, not a parent or child of other data.
    # Inspect declarations even when foreign key enforcement is disabled.
    if db.execute("""SELECT 1 FROM main.sqlite_master AS m
        JOIN pragma_foreign_key_list(m.name, 'main') AS fk
        WHERE m.type='table' AND (
            m.name='advisory_launch_v1' COLLATE NOCASE OR
            fk."table"='advisory_launch_v1' COLLATE NOCASE)
        LIMIT 1""").fetchone():
        raise ValueError("unexpected advisory launch foreign key")
    return True


def validate_snapshot(db):
    """Validate an optional offline marker without initializing or clearing it."""
    return _schema_present(db) and pending(db)


def _require_no_worker_binding(db):
    """Hold the entire marker database until admitted workers are reconciled.

    A binding row is not evidence of drain. Legacy databases without this
    optional schema retain their existing behavior; deletion/rollback of
    the schema cannot be detected by this compatibility guard.
    """
    if db.execute("SELECT 1 FROM main.sqlite_master WHERE "
                  "name='advisory_worker_binding_v1' COLLATE NOCASE LIMIT 1").fetchone() is None:
        return
    # Import lazily: worker admission itself depends on this marker module.
    from .ollama_worker_admission import _require_schema
    _require_schema(db)
    # Never decode receipt fields or treat malformed rows as clearance.
    if db.execute('SELECT 1 FROM main.advisory_worker_binding_v1 LIMIT 1').fetchone() is not None:
        raise PermissionError('admitted worker cleanup unconfirmed; reconcile without replay')


def _live_token(db):
    """Read the durable marker from one initialized live snapshot."""
    _autocommit(db)
    db.execute("BEGIN")
    try:
        _require_durability(db)
        if not _schema_present(db):
            raise ValueError("missing advisory launch schema")
        result = _read(db)
        if result is None:
            _require_no_worker_binding(db)
        db.execute("COMMIT")
        return result
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def live_pending(db):
    """Check an initialized live interlock, not an optional legacy snapshot."""
    return _live_token(db) is not None


def require_armed(db, token):
    """Require the exact durable reservation, without granting launch authority."""
    _validate(token)
    if _live_token(db) != token:
        raise PermissionError("exact advisory launch reservation required")


def _require_mutable_schema(db):
    try:
        if not _schema_present(db):
            raise ValueError("missing advisory launch schema")
    except ValueError as exc:
        raise PermissionError(str(exc)) from None


@contextmanager
def _immediate_transaction(db):
    _autocommit(db)
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


@contextmanager
def _mutation(db):
    with _immediate_transaction(db):
        _require_durability(db)
        _require_mutable_schema(db)
        yield


def arm(db, token):
    _validate(token)
    with _mutation(db):
        _require_no_worker_binding(db)
        if pending(db):
            raise PermissionError("previous advisory cleanup unconfirmed")
        result = db.execute("INSERT INTO main.advisory_launch_v1 VALUES (1,?)", (token,))
        if result.rowcount != 1 or _read(db) != token:
            raise PermissionError("advisory launch marker not persisted")


def clear(db, token):
    # Only the original owner may call this after the supervisor has joined.
    # A persisted token alone is not proof of child death.
    _validate(token)
    with _mutation(db):
        if _read(db) != token:
            raise PermissionError("advisory launch reservation mismatch")
        _require_no_worker_binding(db)
        result = db.execute("DELETE FROM main.advisory_launch_v1 WHERE slot=1 AND reservation_id=?", (token,))
        if result.rowcount != 1 or pending(db):
            raise PermissionError("advisory launch marker changed")
