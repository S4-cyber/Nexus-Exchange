"""Historical observation archive, not an active tender index or verified evidence.

Trusted local single-user storage only. No raw source documents, network access,
commercial permissions, or persistent eligibility decisions.
"""
import json
import sqlite3
import re
from hashlib import sha256
from pathlib import Path
from datetime import datetime
from .scout import normalize, Opportunity, _timestamp, _text, _opportunity_key
from .ocds_identity import release_identity
from .ocds_adapter import TenderObservation
from .pipeline import Review
from .council_screen import screen
from .decimal_amount import amount_text

MAX_ROWS = 10_000
MAX_BATCH = 100
# Canonical JSON is ASCII escaped; even maximum-length Unicode fields fit.
# Bound the payload transferred to Python before decoding corrupt local rows.
MAX_PAYLOAD_BYTES = 40_000

def archive_capacity(connection, *, row_limit, batch_limit):
    """Read a bounded count from the durable archive in the caller's snapshot."""
    if (type(row_limit) is not int or not 1 <= row_limit <= 1_000_000
            or type(batch_limit) is not int or not 1 <= batch_limit <= row_limit):
        raise ValueError('invalid archive capacity limits')
    count = connection.execute('''SELECT COUNT(*) FROM (
        SELECT 1 FROM main.observations_v1 LIMIT ?)''', (row_limit + 1,)).fetchone()[0]
    remaining = max(0, row_limit - count)
    if count > row_limit:
        state = 'OVER_LIMIT'
    elif count == row_limit:
        state = 'FULL'
    elif remaining < batch_limit:
        state = 'NEAR_LIMIT'
    else:
        state = 'AVAILABLE'
    return dict(observations_at_least=count, count_exact=count <= row_limit,
                row_limit=row_limit, remaining=remaining, max_batch=batch_limit, state=state)


def capacity_message(report):
    """Format an internally generated snapshot; no raw observation content."""
    count = str(report['observations_at_least'])
    if not report['count_exact']:
        count = 'at least ' + count
    message = (f"Archive capacity: {count} / {report['row_limit']} observations; "
               f"{report['remaining']} remaining.")
    if report['state'] in ('FULL', 'OVER_LIMIT'):
        message += ' Capacity review required; no automatic deletion.'
    elif report['state'] == 'NEAR_LIMIT':
        message += ' Less than one maximum batch remains; plan retention review.'
    return message


def archive_rollover_inventory(connection, *, row_limit=MAX_ROWS):
    """Count release identities in a read-only snapshot; never authorize removal.

    Additional observations are not deletion candidates. This does not inspect
    evidence references, lineage, timestamps, payloads, or backup integrity.
    """
    if type(row_limit) is not int or not 1 <= row_limit <= MAX_ROWS:
        raise ValueError('invalid rollover inventory limit')
    if not connection.in_transaction or connection.execute('PRAGMA query_only').fetchone() != (1,):
        raise ValueError('read-only archive snapshot required')
    capacity = archive_capacity(connection, row_limit=row_limit, batch_limit=1)
    count = capacity['observations_at_least']
    distinct = additional = None
    if capacity['count_exact']:
        total, valid, distinct = connection.execute('''WITH identities AS (
            SELECT CASE WHEN typeof(opportunity_key)='text'
                AND length(CAST(opportunity_key AS BLOB))=64
                AND length(opportunity_key)=64
                AND opportunity_key NOT GLOB '*[^0-9a-f]*'
                THEN opportunity_key END AS valid_key
            FROM main.observations_v1)
            SELECT COUNT(*), COUNT(valid_key), COUNT(DISTINCT valid_key COLLATE BINARY)
            FROM identities''').fetchone()
        if total != count or valid != count:
            raise ValueError('invalid archive observation identity')
        additional = count - distinct
    return dict(observations_at_least=count, count_exact=capacity['count_exact'],
                distinct_release_count=distinct, additional_observation_count=additional,
                reference_coverage_verified=False, backup_verified=False, removal_authorized=False)


def rollover_message(report):
    """Display internally generated counts without implying retention eligibility."""
    if report['count_exact']:
        message = (f"Distinct release identities: {report['distinct_release_count']}; "
                   f"additional historical observations: {report['additional_observation_count']}.")
    else:
        message = 'Rollover inventory incomplete; archive exceeds its review limit.'
    return message + ' Backup and reference coverage not verified. No removal authorized.'


def _encode(item):
    if type(item) is not TenderObservation or type(item.opportunity) is not Opportunity:
        raise ValueError("normalized tender observation required")
    o = item.opportunity
    if type(item.release_key) is not str or not re.fullmatch("[0-9a-f]{64}", item.release_key):
        raise ValueError("invalid release key")
    if item.release_key != o.external_id:
        raise ValueError("release key mismatch")
    if type(item.published_at) is not datetime or item.published_at.utcoffset() is None:
        raise ValueError("aware publication required")
    if type(o.retrieved_at) is not datetime or o.retrieved_at.utcoffset() is None:
        raise ValueError("aware retrieval required")
    raw = dict(source=o.source, external_id=o.external_id, title=o.title,
        source_url=o.source_url, retrieved_at=o.retrieved_at.isoformat(),
        deadline=o.deadline.isoformat() if o.deadline is not None else None,
        currency=o.currency, amount=amount_text(o.amount) if o.amount is not None else None)
    canonical = normalize(raw)
    if canonical != o:
        raise ValueError("noncanonical opportunity")
    published = _timestamp(item.published_at.isoformat())
    if published > canonical.retrieved_at:
        raise ValueError("future publication")
    # Use normalized timestamps and canonical decimal text for idempotency.
    raw["retrieved_at"] = canonical.retrieved_at.isoformat(timespec="microseconds")
    raw["deadline"] = canonical.deadline.isoformat() if canonical.deadline is not None else None
    if canonical.amount is not None:
        raw["amount"] = amount_text(canonical.amount)
        if "." in raw["amount"]:
            raw["amount"] = raw["amount"].rstrip("0").rstrip(".")
    payload = json.dumps(dict(raw=raw,published_at=published.isoformat()),
        sort_keys=True,separators=(",",":"),allow_nan=False)
    return canonical.key, raw["retrieved_at"], payload

_OBSERVATION_PROJECTION = """SELECT
    CASE WHEN typeof(opportunity_key)='text' AND length(CAST(opportunity_key AS BLOB))=64
        THEN opportunity_key ELSE NULL END,
    CASE WHEN typeof(retrieved_at)='text' AND length(CAST(retrieved_at AS BLOB))<=64
        THEN retrieved_at ELSE NULL END,
    CASE WHEN typeof(payload)='text' AND length(CAST(payload AS BLOB))<=?
        THEN payload ELSE NULL END
    FROM main.observations_v1"""


def _decode_stored_observation(key,stamp,payload):
    if key is None or stamp is None or payload is None:
        raise ValueError("invalid stored observation")
    try:
        data=json.loads(payload)
    except (ValueError, RecursionError) as exc:
        raise ValueError("invalid stored observation") from exc
    if (type(data) is not dict or set(data)!={"raw","published_at"}
            or type(data["raw"]) is not dict or type(data["published_at"]) is not str):
        raise ValueError("invalid stored observation")
    o=normalize(data["raw"])
    item=TenderObservation(o,o.external_id,_timestamp(data["published_at"]))
    if _encode(item)!=(key,stamp,payload):
        raise ValueError("invalid stored observation")
    return item


def inspect_archive_pins(connection, pins):
    """Check supplied historical pins only, not discovery of all references.

    Match exact key, normalized retrieval time and canonical payload digest.
    A superseded observation can match; no current eligibility or removal
    authority follows. Caller must provide a trusted query-only snapshot.
    """
    if not connection.in_transaction or connection.execute('PRAGMA query_only').fetchone() != (1,):
        raise ValueError('read-only archive snapshot required')
    if type(pins) not in (list, tuple) or not 1 <= len(pins) <= MAX_BATCH:
        raise ValueError('bounded nonempty archive pin list required')
    expected = {}
    for pin in pins:
        if type(pin) is not dict or set(pin) != {
                'opportunity_key', 'retrieved_at', 'archive_observation_sha256'}:
            raise ValueError('invalid archive pin schema')
        key, digest = pin['opportunity_key'], pin['archive_observation_sha256']
        if any(type(value) is not str or len(value) != 64 or
               not re.fullmatch('[0-9a-f]{64}', value) for value in (key, digest)):
            raise ValueError('invalid archive pin identity')
        stamp = _timestamp(pin['retrieved_at']).isoformat(timespec='microseconds')
        identity = (key, stamp)
        if identity in expected:
            raise ValueError('duplicate archive pin identity')
        expected[identity] = digest
    count = connection.execute('''SELECT COUNT(*) FROM (
        SELECT 1 FROM main.observations_v1 LIMIT ?)''', (MAX_ROWS + 1,)).fetchone()[0]
    if count > MAX_ROWS:
        raise ValueError('archive capacity review required')
    matched = missing = mismatched = 0
    for (key, stamp), digest in expected.items():
        rows = connection.execute(_OBSERVATION_PROJECTION + '''
            WHERE opportunity_key COLLATE BINARY=? AND retrieved_at COLLATE BINARY=? LIMIT 2''',
            (MAX_PAYLOAD_BYTES, key, stamp)).fetchall()
        if not rows:
            missing += 1
            continue
        if len(rows) != 1:
            raise ValueError('duplicate archive observation')
        stored_key, stored_stamp, payload = rows[0]
        _decode_stored_observation(stored_key, stored_stamp, payload)
        if (stored_key, stored_stamp) != (key, stamp):
            raise ValueError('archive pin scope mismatch')
        if sha256(payload.encode('utf-8')).hexdigest() == digest:
            matched += 1
        else:
            mismatched += 1
    return dict(supplied=len(expected), matched=matched, missing=missing,
                mismatched=mismatched, supplied_pins_matched=matched == len(expected),
                reference_coverage_verified=False, removal_authorized=False)


def validate_process_lineage_snapshot(connection, observed_keys):
    """Validate stored lineage against already validated observation keys.

    Legacy missing lineage is permitted; no source truth or coverage claim.
    """
    if not connection.in_transaction or connection.execute('PRAGMA query_only').fetchone() != (1,):
        raise ValueError('read-only archive snapshot required')
    if type(observed_keys) is not set or len(observed_keys) > MAX_ROWS:
        raise ValueError('invalid archive lineage observation scope')
    objects = connection.execute("""SELECT type, name COLLATE BINARY='process_lineage_v1'
        FROM main.sqlite_master WHERE name COLLATE NOCASE='process_lineage_v1' LIMIT 2""").fetchall()
    if not objects:
        return 0
    if objects != [('table', 1)]:
        raise ValueError('invalid archive lineage schema')
    if connection.execute("""SELECT 1 FROM main.sqlite_master
        WHERE type='trigger' AND tbl_name COLLATE NOCASE='process_lineage_v1' LIMIT 1""").fetchone() is not None:
        raise ValueError('archive lineage mutation hooks not permitted')
    seen = set()
    scopes = {}
    for key, publisher, ocid, release_id in connection.execute("""SELECT
        CASE WHEN typeof(opportunity_key)='text' AND length(CAST(opportunity_key AS BLOB))=64
            THEN opportunity_key END,
        CASE WHEN typeof(publisher)='text' AND length(CAST(publisher AS BLOB))<=400
            THEN publisher END,
        CASE WHEN typeof(ocid)='text' AND length(CAST(ocid AS BLOB))<=1024 THEN ocid END,
        CASE WHEN typeof(release_id)='text' AND length(CAST(release_id AS BLOB))<=1024 THEN release_id END
        FROM main.process_lineage_v1 LIMIT ?""", (MAX_ROWS + 1,)):
        try:
            if _text(publisher, 100) != publisher or _text(ocid, 256) != ocid:
                raise ValueError('noncanonical process scope')
            expected = _opportunity_key(publisher, release_identity(publisher, {'ocid': ocid, 'id': release_id}))
        except ValueError as exc:
            raise ValueError('invalid archive lineage identity') from exc
        if key != expected or key not in observed_keys or key in seen:
            raise ValueError('invalid archive lineage reference')
        seen.add(key)
        scope = (publisher, ocid)
        scopes[scope] = scopes.get(scope, 0) + 1
        if scopes[scope] > MAX_BATCH:
            raise ValueError('archive lineage capacity review required')
    return len(seen)


def validate_observation_snapshot(connection):
    """Validate every bounded observation, not source truth or reference coverage."""
    if not connection.in_transaction or connection.execute('PRAGMA query_only').fetchone() != (1,):
        raise ValueError('read-only archive snapshot required')
    count = connection.execute('''SELECT COUNT(*) FROM (
        SELECT 1 FROM main.observations_v1 LIMIT ?)''', (MAX_ROWS + 1,)).fetchone()[0]
    if count > MAX_ROWS:
        raise ValueError('archive capacity review required')
    seen = set()
    for key, stamp, payload in connection.execute(_OBSERVATION_PROJECTION + ' LIMIT ?',
                                                  (MAX_PAYLOAD_BYTES, MAX_ROWS + 1)):
        _decode_stored_observation(key, stamp, payload)
        identity = (key, stamp)
        if identity in seen:
            raise ValueError('duplicate archive observation')
        seen.add(identity)
    if len(seen) != count:
        raise ValueError('archive observation count mismatch')
    validate_process_lineage_snapshot(connection, {key for key, _ in seen})
    return count


class OpportunityArchive:
    # Use the durable namespace explicitly: connection-local TEMP objects
    # must never hide history, defeat capacity checks or receive observations.
    def __init__(self,path):
        self.db = sqlite3.connect(path,timeout=5,isolation_level=None)
        try:
            self.db.execute("PRAGMA trusted_schema=OFF")
            self.db.execute("PRAGMA synchronous=FULL")
            self.db.execute("""CREATE TABLE IF NOT EXISTS main.observations_v1 (
                opportunity_key TEXT NOT NULL, retrieved_at TEXT NOT NULL,
                payload TEXT NOT NULL, PRIMARY KEY(opportunity_key,retrieved_at))""")
            self.db.execute("""CREATE TABLE IF NOT EXISTS main.process_lineage_v1 (
                opportunity_key TEXT PRIMARY KEY NOT NULL, publisher TEXT NOT NULL,
                ocid TEXT NOT NULL, release_id TEXT NOT NULL)""")
            self.db.execute("""CREATE INDEX IF NOT EXISTS main.process_lineage_scope_v1
                ON process_lineage_v1(publisher,ocid)""")
        except BaseException:
            self.db.close()
            raise

    @classmethod
    def open_read_only(cls, path):
        """Open an existing local archive without schema creation or migration."""
        path = Path(path)
        if not path.is_absolute() or path.is_symlink() or not path.is_file():
            raise ValueError("COMPILED_ARCHIVE_UNAVAILABLE")
        archive = cls.__new__(cls)
        archive.db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True,
                                     timeout=5, isolation_level=None)
        try:
            archive.db.execute("PRAGMA trusted_schema=OFF")
            archive.db.execute("PRAGMA query_only=ON")
            archive.db.execute("BEGIN")
            return archive
        except BaseException:
            archive.db.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self,*exc):
        self.db.close()

    def record(self, observations):
        if type(observations) not in (list,tuple) or len(observations)>MAX_BATCH:
            raise ValueError("bounded observation batch required")
        return self._record([_encode(item) for item in observations], ())

    def record_reviews(self, reviews):
        """Store a bounded review batch with optional source-asserted lineage.

        Screening decisions are not persisted. Validate all rows and lineage
        before the single transaction, including batches spanning processes.
        """
        if type(reviews) not in (list,tuple) or len(reviews)>MAX_BATCH:
            raise ValueError("bounded review batch required")
        rows, lineage = [], []
        for review in reviews:
            if type(review) is not Review:
                raise ValueError("normalized review required")
            item = review.observation
            row = _encode(item)
            rows.append(row)
            if review.lineage is None:
                continue
            if type(review.lineage) is not tuple or len(review.lineage)!=2:
                raise ValueError("invalid release lineage")
            ocid, release_id = review.lineage
            publisher = item.opportunity.source
            self._validate_process(publisher,ocid)
            digest = release_identity(publisher,{"ocid":ocid,"id":release_id})
            if item.release_key!=digest:
                raise ValueError("release lineage mismatch")
            lineage.append((row[0],publisher,ocid,release_id))
        return self._record(rows,lineage)

    def record_for_process(self,publisher,ocid,observations_by_release):
        """Atomically register exact source-asserted lineage and observations.

        An explicit importer must supply the original release IDs. Legacy
        observations are not guessed or backfilled without matching evidence.
        This records active snapshots only, not completeness or current status.
        """
        self._validate_process(publisher,ocid)
        if type(observations_by_release) is not dict or not 1<=len(observations_by_release)<=MAX_BATCH:
            raise ValueError("bounded nonempty release mapping required")
        rows, lineage = [], []
        for release_id,item in observations_by_release.items():
            row = _encode(item)
            digest = release_identity(publisher,{"ocid":ocid,"id":release_id})
            if item.opportunity.source!=publisher or item.release_key!=digest:
                raise ValueError("release lineage mismatch")
            rows.append(row)
            lineage.append((row[0],publisher,ocid,release_id))
        return self._record(rows,lineage)

    @staticmethod
    def _validate_process(publisher,ocid):
        if _text(publisher,100)!=publisher or _text(ocid,256)!=ocid:
            raise ValueError("noncanonical process scope")

    def _record(self,rows,lineage):
        inserted = 0
        self.db.execute("BEGIN IMMEDIATE")
        try:
            # Reject mutation hooks before a write can report nonexistent or
            # altered evidence. Inspect both namespaces, without reading SQL bodies.
            if self.db.execute("""SELECT 1 FROM main.sqlite_master
                WHERE type='trigger' AND tbl_name COLLATE NOCASE IN ('observations_v1','process_lineage_v1')
                UNION ALL SELECT 1 FROM temp.sqlite_master
                WHERE type='trigger' AND tbl_name COLLATE NOCASE IN ('observations_v1','process_lineage_v1')
                LIMIT 1""").fetchone() is not None:
                raise ValueError("archive mutation hooks not permitted")
            count = self.db.execute("SELECT COUNT(*) FROM main.observations_v1").fetchone()[0]
            for key,stamp,payload in rows:
                # Compare exact stored bytes in SQLite, never transfer a corrupt
                # or oversized prior payload to Python during idempotency checks.
                prior = self.db.execute("""SELECT CASE WHEN typeof(payload)='text'
                    AND length(CAST(payload AS BLOB))<=?
                    THEN CAST(payload AS BLOB)=CAST(? AS BLOB) ELSE 0 END
                    FROM main.observations_v1 WHERE opportunity_key=? AND retrieved_at=?""",
                    (MAX_PAYLOAD_BYTES,payload,key,stamp)).fetchone()
                if prior is not None:
                    if prior[0]!=1:
                        raise ValueError("conflicting observation")
                    continue
                if count+inserted>=MAX_ROWS:
                    raise ValueError("archive capacity review required")
                cursor = self.db.execute("INSERT INTO main.observations_v1 (opportunity_key,retrieved_at,payload) VALUES (?,?,?)",(key,stamp,payload))
                if cursor.rowcount != 1:
                    raise ValueError("archive observation write not confirmed")
                inserted += 1
            for key,publisher,ocid,release_id in lineage:
                prior = self.db.execute("""SELECT publisher=? AND ocid=? AND release_id=?
                    FROM main.process_lineage_v1 WHERE opportunity_key=?""",
                    (publisher,ocid,release_id,key)).fetchone()
                if prior is not None:
                    if prior[0]!=1:
                        raise ValueError("conflicting process lineage")
                    continue
                # Do not create a process that the bounded history reader
                # cannot retrieve. Existing identities remain idempotent.
                scope_count = self.db.execute("""SELECT COUNT(*) FROM (
                    SELECT 1 FROM main.process_lineage_v1
                    WHERE publisher=? AND ocid=? LIMIT ?)""",
                    (publisher,ocid,MAX_BATCH)).fetchone()[0]
                if scope_count>=MAX_BATCH:
                    raise ValueError("process lineage capacity review required")
                cursor = self.db.execute("INSERT INTO main.process_lineage_v1 VALUES (?,?,?,?)",
                    (key,publisher,ocid,release_id))
                if cursor.rowcount != 1:
                    raise ValueError("archive lineage write not confirmed")
            self.db.execute("COMMIT")
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise
        return inserted

    def capacity(self):
        """Report observation capacity without reading payloads or granting writes."""
        return archive_capacity(self.db, row_limit=MAX_ROWS, batch_limit=MAX_BATCH)

    def rollover_inventory(self):
        """Report historical identity counts within an existing read-only snapshot."""
        return archive_rollover_inventory(self.db)

    def recent(self,*,now,limit=20):
        """Return historical observations, re-screened at explicit evaluation time."""
        return self._history(now=now,limit=limit,opportunity_keys=None)

    def history_for(self,opportunity_key,*,now,limit=20):
        """Re-screen observations for one exact release-derived opportunity key.

        This is not a cross-release contracting-process index or authority to act.
        The scope is applied before the limit; an unknown key returns no rows.
        """
        if type(opportunity_key) is not str or not re.fullmatch("[0-9a-f]{64}", opportunity_key):
            raise ValueError("invalid opportunity key")
        return self._history(now=now,limit=limit,opportunity_keys=(opportunity_key,))

    def match_latest_observation(self, observation, *, now):
        """Compare exact canonical normalized payload for one release-derived key.

        This read neither stores the supplied observation nor authenticates
        its original document. Latest means only the selected release key.
        """
        expected = _encode(observation)
        rows = self.history_for(expected[0], now=now, limit=1)
        if len(rows) != 1 or _encode(rows[0].observation) != expected:
            raise ValueError("COMPILED_ARCHIVE_OBSERVATION_MISSING_OR_CHANGED")
        return sha256(expected[2].encode("utf-8")).hexdigest()

    def history_for_process(self,publisher,ocid,release_ids,*,now,limit=20):
        """Re-screen history for explicitly supplied releases of one process.

        This resolves only the supplied exact IDs, including legacy observations
        without recorded process identifiers, not an inferred or exhaustive
        lineage. Missing releases/cancellations may exist: results are historical
        observations, never current tender status or execution authority.
        """
        if type(release_ids) not in (list,tuple) or not 1<=len(release_ids)<=MAX_BATCH:
            raise ValueError("bounded nonempty release list required")
        if _text(publisher,100)!=publisher:
            raise ValueError("noncanonical publisher")
        keys=tuple(_opportunity_key(publisher,release_identity(publisher,
            {"ocid":ocid,"id":release_id})) for release_id in release_ids)
        if len(set(keys))!=len(keys):
            raise ValueError("duplicate release identity")
        return self._history(now=now,limit=limit,opportunity_keys=keys)

    def known_process_history(self,publisher,ocid,*,now,limit=20):
        """Re-screen registered releases only; absence is not evidence of closure.

        Fail closed rather than silently truncating a process with too many
        known release identities. No inference about cancellation or authority.
        """
        self._validate_process(publisher,ocid)
        rows = self.db.execute("""SELECT
            CASE WHEN typeof(opportunity_key)='text' AND length(CAST(opportunity_key AS BLOB))=64
                THEN opportunity_key ELSE NULL END,
            CASE WHEN typeof(release_id)='text' AND length(CAST(release_id AS BLOB))<=1024
                THEN release_id ELSE NULL END
            FROM main.process_lineage_v1 WHERE publisher=? AND ocid=?
            ORDER BY opportunity_key LIMIT ?""",(publisher,ocid,MAX_BATCH+1)).fetchall()
        if len(rows)>MAX_BATCH:
            raise ValueError("process lineage capacity review required")
        keys = []
        for key,release_id in rows:
            try:
                expected = _opportunity_key(publisher,release_identity(publisher,
                    {"ocid":ocid,"id":release_id}))
            except ValueError as exc:
                raise ValueError("invalid stored lineage") from exc
            if key!=expected:
                raise ValueError("invalid stored lineage")
            keys.append(key)
        return self._history(now=now,limit=limit,opportunity_keys=tuple(keys))

    def _history(self,*,now,limit,opportunity_keys):
        if type(limit) is not int or not 1<=limit<=100:
            raise ValueError("invalid history limit")
        if type(now) is not datetime or now.utcoffset() is None:
            raise ValueError("aware evaluation time required")
        if opportunity_keys == ():
            return ()
        result=[]
        # Bound all projected fields before materializing corrupt rows.
        # Keep filtering/order on the stored identities and reject, not skip,
        # an invalid selected row. Canonical re-encoding still decides validity.
        query=_OBSERVATION_PROJECTION
        params=(MAX_PAYLOAD_BYTES,)
        if opportunity_keys is not None:
            query += " WHERE opportunity_key IN (" + ",".join("?" for _ in opportunity_keys) + ")"
            params += opportunity_keys
        query += " ORDER BY retrieved_at DESC,opportunity_key LIMIT ?"
        rows=self.db.execute(query,params+(limit,))
        for key,stamp,payload in rows:
            item=_decode_stored_observation(key,stamp,payload)
            result.append(Review(item,screen(item.opportunity,now=now)))
        return tuple(result)
