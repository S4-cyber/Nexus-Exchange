"""Read-only semantic checks on a closed, byte-verified Scout backup.

Project bounded ASCII before decoding. Retain just the observation index, never
the entire set of payloads. Historical references bind to their exact editions,
independent of display limits, today's profile and the current wall clock.
"""
import json
import sqlite3

from . import checklist_store as checklist
from . import discovery_history as discovery
from . import lead_store as leads
from . import owner_profile as profiles


def _rows(db, table, fields, limit):
    """Table/column names and limits come only from the fixed queries below."""
    columns = [
        f"CASE WHEN typeof({key})='text' AND length(CAST({key} AS BLOB)) <= {size} "
        f"THEN CAST({key} AS BLOB) END" for key, size in fields
    ]
    cursor = db.execute(f"SELECT {','.join(columns)} FROM main.{table} LIMIT ?", (limit + 1,))
    try:
        for count, row in enumerate(cursor, 1):
            if count > limit or any(type(v) is not bytes for v in row):
                raise ValueError("Scout snapshot storage or capacity mismatch")
            yield tuple(v.decode("ascii") for v in row)
    finally:
        cursor.close()


def _observations(db):
    index: dict[tuple[str, str, str], str] = {}
    fields = (("source", 32), ("lead_key", 64), ("retrieved_at", 40),
              ("payload", leads.MAX_PAYLOAD), ("payload_sha256", 64))
    for source, key, stamp, encoded, digest in _rows(
            db, "scout_observations_v1", fields, leads.MAX_ROWS):
        record = leads._restore(encoded, digest)
        identity = (source, key, stamp)
        if identity in index or identity != (record["source"], record["key"], record["retrieved_at"]):
            raise ValueError("Scout observation identity mismatch")
        index[identity] = digest
    return index


def _receipts(db, observations):
    # Lead archives predating search receipts do not have this table.
    schema = db.execute("SELECT type FROM main.sqlite_master WHERE name=? COLLATE NOCASE",
                        ("scout_search_receipts_v1",)).fetchone()
    if schema is None:
        return
    if schema != ("table",):
        raise ValueError("Scout search receipt table required")
    seen = set()
    fields = (("task_id", 32), ("completed_at", 40), ("payload", discovery.MAX_PAYLOAD),
              ("payload_sha256", 64))
    for task, stamp, encoded, digest in _rows(
            db, "scout_search_receipts_v1", fields, discovery.MAX_RECEIPTS):
        receipt = discovery._decode_receipt(encoded)
        if (leads._digest(encoded) != digest or leads._json(receipt) != encoded or task in seen
                or (task, stamp) != (receipt["task_id"], receipt["completed_at"])):
            raise ValueError("Scout search receipt identity mismatch")
        seen.add(task)
        # Legacy receipts never asserted individual observation references.
        for source, key, retrieved, pin in receipt.get("observation_refs", ()):
            if observations.get((source, key, retrieved)) != pin:
                raise ValueError("Scout search receipt lost its saved observation")


def _checklists(db, observations):
    seen = set()
    fields = (("scope", 64), ("payload", checklist.MAX_PAYLOAD), ("digest", 64))
    for scope, encoded, digest in _rows(db, "scout_checklists_v1", fields, checklist.MAX_CONTEXTS):
        context = checklist._context(json.loads(encoded)["context"])
        record = checklist._decode(encoded, digest, context)
        if (scope in seen or scope != checklist._digest(checklist._json(context))
                or not 1 <= len(record["entries"]) <= record["generation"]):
            raise ValueError("Scout checklist scope or revision mismatch")
        seen.add(scope)
        identity = (context["source"], context["lead_key"], context["retrieved_at"])
        if observations.get(identity) != context["observation_sha256"]:
            raise ValueError("Scout checklist lost its saved observation")


def _profile(db):
    slots = db.execute("SELECT typeof(slot)='integer' AND slot=1 "
                       "FROM main.owner_profile_v1 LIMIT 2").fetchall()
    if slots not in ([], [(1,)]):
        raise ValueError("Invalid saved profile slot")
    for encoded, digest in _rows(db, "owner_profile_v1", (("payload", 8192), ("digest", 64)), 1):
        profile = profiles.normalize_profile(json.loads(encoded))
        if profiles._json(profile) != encoded or profiles.profile_revision(profile) != digest:
            raise ValueError("Invalid saved profile")


def validate(directory, names, open_snapshot):
    """Inspect only files already selected by the verified backup inventory."""
    try:
        observations = {}
        if "scout-leads.sqlite3" in names:
            with open_snapshot(directory / "scout-leads.sqlite3") as db:
                observations = _observations(db)
                _receipts(db, observations)
        if "scout-todo.sqlite3" in names:
            with open_snapshot(directory / "scout-todo.sqlite3") as db:
                _checklists(db, observations)
        if "owner-profile.sqlite3" in names:
            with open_snapshot(directory / "owner-profile.sqlite3") as db:
                _profile(db)
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError, sqlite3.Error):
        # Provider titles, preferences and owner notes stay out of diagnostics.
        raise ValueError("Invalid Scout history, checklist or saved profile in backup") from None
