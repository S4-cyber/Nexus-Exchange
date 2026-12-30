"""Bounded historical source observations, never a current-tender or authority index."""
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import re
import sqlite3
from pathlib import Path
from types import MappingProxyType
from .governor import Action, decide
from .scout import _text, _timestamp, normalize, _opportunity_key, MAX_EXCERPT, source_excerpt
from .revenue_pathways import CHECKS
from .sam_search import notice_url as sam_url
from .ted_search import notice_url as ted_url
from .fts_search import notice_url as fts_url
from .cf_search import notice_url as cf_url
from .canada_search import notice_url as canada_url
from .usaspending_search import award_url, metadata as award_metadata, CONTRACTOR_TASKS
from .owner_profile import reported_codes, rank_history, profile_revision
from .uk_release_conflicts import ProcessIdentityReview, adverse_identity, status_conflict

SOURCES=MappingProxyType({
    "nexus-sam-research-v1":("sam",sam_url),
    "nexus-ted-research-v1":("ted",ted_url),
    "nexus-fts-research-v1":("uk_tender",fts_url),
    "nexus-cf-research-v1":("uk_contracts",cf_url),
    "nexus-canada-research-v1":("canada",canada_url),
    "nexus-usaspending-research-v1":("usaspending",award_url),
})
MAX_ROWS=10000
MAX_BATCH=75
MAX_AGE=timedelta(hours=24)
MAX_PAYLOAD=32768

def _json(value):
    return json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False)

def _digest(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()

def _permit(halted):
    decision=decide(Action.RESEARCH_LOCAL,halted=halted)
    if not decision.allowed:
        raise PermissionError(decision.reason)

def _now(now):
    if type(now) is not datetime or now.utcoffset() is None:
        raise ValueError("aware time required")
    return now.astimezone(timezone.utc)

def _calendar(value):
    if value is None:
        return None
    if type(value) is not str or not re.fullmatch("[0-9]{4}-[0-9]{2}-[0-9]{2}",value):
        raise ValueError("invalid reported date")
    return date.fromisoformat(value).isoformat()

def _hashes(values):
    if type(values) is not list or not 1<=len(values)<=3 or any(
            type(v) is not str or not re.fullmatch("[0-9a-f]{64}",v) for v in values):
        raise ValueError("invalid page digests")
    return list(values)

def _report_inputs(report):
    if type(report) is not dict or report.get("format") not in SOURCES:
        raise ValueError("supported source report required")
    rows=report.get("leads")
    if type(rows) is not list or len(rows)>MAX_BATCH or type(report.get("returned")) is not int or report["returned"]!=len(rows):
        raise ValueError("invalid report count")
    hashes=_hashes(report.get("page_sha256"))
    truncated=report.get("truncated")
    if type(truncated) is not bool:
        raise ValueError("invalid truncation state")
    return rows, hashes, truncated


class ArchiveCapacityError(ValueError):
    """A bounded observation or search-receipt archive has reached its limit."""


class ResultChangedError(ValueError):
    """The displayed result no longer matches the current archived observation."""


def _notice_identity(source, notice):
    if source == 'ted':
        seq, year = notice.split('-')
        return str(int(seq)) + '-' + year
    if source in ('sam', 'canada'):
        return notice.casefold()
    return notice


def observation_time(value):
    """Canonical UTC text for archive order, observation identity and brief review."""
    return _timestamp(value).isoformat(timespec="microseconds")


def _project(fmt,lead,hashes,truncated):
    if type(lead) is not dict or fmt not in SOURCES:
        raise ValueError("unknown lead source")
    source,link_for=SOURCES[fmt]
    notice=lead.get("notice_id")
    url=link_for(notice)
    if lead.get("source_url")!=url:
        raise ValueError("noncanonical source link")
    if lead.get("execution_eligible") is not False or lead.get("external_authority") is not False or lead.get("cash_exposure") is not None:
        raise ValueError("authority or cost claims forbidden in historical source records")
    if type(lead.get("research_candidate")) is not bool or type(truncated) is not bool:
        raise ValueError("invalid historical screening")
    identity=_notice_identity(source, notice)
    stamp=observation_time(lead.get("retrieved_at"))
    deadline=lead.get("deadline")
    op=normalize(dict(source=source,external_id=identity,title=lead.get("title"),
        source_url=url,retrieved_at=stamp,deadline=deadline,currency=None,amount=None))
    # The archive, live activity and native report must all be able to represent this title.
    op.title.encode("utf-8")
    reasons=lead.get("blockers")
    if type(reasons) is not list or not 1<=len(reasons)<=64 or any(
            type(r) is not str or not re.fullmatch("[A-Z][A-Z0-9_]{0,95}",r) for r in reasons):
        raise ValueError("invalid reason codes")
    if "CASH_EXPOSURE_UNKNOWN" not in reasons or "OWNER_APPROVAL_REQUIRED" not in reasons:
        raise ValueError("required review blockers missing")
    ocid=None
    release_date=None
    if source in ("uk_tender","uk_contracts"):
        ocid=lead.get("ocid")
        if type(ocid) is not str or not re.fullmatch("ocds-[A-Za-z0-9-]{1,240}",ocid):
            raise ValueError("invalid UK process identity")
        release_date=_timestamp(lead.get("release_date")).isoformat()
    payload=dict(format=fmt,source=source,key=op.key,notice_id=notice,
        title=op.title,source_url=op.source_url,retrieved_at=stamp,
        deadline=op.deadline.isoformat() if op.deadline else None,
        earliest_deadline_date=_calendar(lead.get("earliest_deadline_date")),
        ocid=ocid,release_date=release_date,
        research_candidate_at_collection=lead["research_candidate"],
        blockers=list(dict.fromkeys(reasons)),page_sha256=_hashes(hashes),
        collection_truncated=truncated)
    if source=="usaspending":
        if lead["research_candidate"] or deadline is not None or payload["earliest_deadline_date"] is not None or "HISTORICAL_AWARD_NOT_SOLICITATION" not in reasons:
            raise ValueError("award intelligence cannot be tender eligibility")
        payload["award_metadata"]=award_metadata(lead.get("award_metadata"))
        if payload["award_metadata"]["recipient"]!=op.title:
            raise ValueError("award recipient mismatch")
    if "source_description_excerpt" in lead:
        if source not in ("canada", "uk_tender", "uk_contracts", "ted"):
            raise ValueError("description excerpt not supported for this source")
        excerpt=_text(lead["source_description_excerpt"],MAX_EXCERPT)
        if source_excerpt(excerpt)!=excerpt:
            raise ValueError("invalid source description excerpt")
        payload["source_description_excerpt"]=excerpt
    codes=reported_codes(source,lead)
    if codes:
        payload["reported_codes"]=codes
    encoded=_json(payload)
    if len(encoded)>MAX_PAYLOAD:
        raise ValueError("lead payload exceeds limit")
    return payload,encoded

def bounded_payload_columns(limit):
    """Project only bounded TEXT bytes; invalid storage becomes NULL."""
    if type(limit) is not int or not 1 <= limit <= 32768:
        raise ValueError("invalid stored payload limit")
    return (f"CASE WHEN typeof(payload)='text' AND length(CAST(payload AS BLOB))<={limit} "
            "THEN CAST(payload AS BLOB) END, "
            "CASE WHEN typeof(payload_sha256)='text' AND length(CAST(payload_sha256 AS BLOB))=64 "
            "THEN CAST(payload_sha256 AS BLOB) END")


def stored_pair(encoded,digest,*,error):
    """Decode bounded canonical ASCII without SQLite implicit UTF-8 decoding."""
    if type(encoded) is not bytes or type(digest) is not bytes:
        raise ValueError(error)
    try:
        return encoded.decode("ascii"),digest.decode("ascii")
    except UnicodeDecodeError as exc:
        raise ValueError(error) from exc


def _restore(encoded,digest):
    if type(encoded) is not str or len(encoded)>MAX_PAYLOAD or _digest(encoded)!=digest:
        raise ValueError("stored observation integrity mismatch")
    try:
        p=json.loads(encoded)
        lead=dict(p,research_candidate=p["research_candidate_at_collection"],
            execution_eligible=False,external_authority=False,cash_exposure=None)
        restored,canonical=_project(p["format"],lead,p["page_sha256"],p["collection_truncated"])
    except (KeyError,TypeError,RecursionError,OverflowError) as exc:
        raise ValueError("stored observation schema mismatch") from exc
    if canonical!=encoded:
        raise ValueError("stored observation schema mismatch")
    return restored

class LeadStore:
    """Trusted single-user local database. No credentials or raw provider reports."""
    def __init__(self,path):
        self.db=sqlite3.connect(path,timeout=5,isolation_level=None)
        try:
            self.db.execute("PRAGMA trusted_schema=OFF")
            self.db.execute("PRAGMA synchronous=FULL")
            self.db.execute("""CREATE TABLE IF NOT EXISTS main.scout_observations_v1(
                source TEXT NOT NULL, lead_key TEXT NOT NULL, retrieved_at TEXT NOT NULL,
                payload TEXT NOT NULL, payload_sha256 TEXT NOT NULL,
                PRIMARY KEY(source,lead_key,retrieved_at))""")
            self.db.execute("""CREATE INDEX IF NOT EXISTS main.scout_recent_v1
                ON scout_observations_v1(retrieved_at DESC,source,lead_key)""")
            from .discovery_history import initialize
            initialize(self.db)
        except BaseException:
            self.db.close()
            raise

    @classmethod
    def open_read_only(cls, path):
        """Open an existing local Scout archive without schema initialization."""
        path = Path(path)
        if not path.is_absolute() or path.is_symlink() or not path.is_file():
            raise ValueError("SCOUT_ARCHIVE_UNAVAILABLE")
        store = cls.__new__(cls)
        store.db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True,
                                   timeout=5, isolation_level=None)
        try:
            store.db.execute("PRAGMA trusted_schema=OFF")
            store.db.execute("PRAGMA query_only=ON")
            return store
        except BaseException:
            store.db.close()
            raise

    def __enter__(self):
        return self
    def __exit__(self,*exc):
        self.db.close()

    def capacity_status(self, *, requires_receipt=False, halted=None):
        """Bounded count-only preflight; not a reservation or integrity audit."""
        _permit(halted)
        if type(requires_receipt) is not bool:
            raise ValueError("Explicit receipt requirement required.")
        row = self.db.execute("""SELECT
            (SELECT COUNT(*) FROM (SELECT 1 FROM main.scout_observations_v1 LIMIT ?))""",
            (MAX_ROWS+1,)).fetchone()
        used = row[0]
        if not 0 <= used <= MAX_ROWS:
            raise ValueError("Observation archive exceeds capacity.")
        receipt_remaining = None
        if requires_receipt:
            from .discovery_history import MAX_RECEIPTS
            count = self.db.execute("""SELECT COUNT(*) FROM
                (SELECT 1 FROM main.scout_search_receipts_v1 LIMIT ?)""",
                (MAX_RECEIPTS+1,)).fetchone()[0]
            if not 0 <= count <= MAX_RECEIPTS:
                raise ValueError("Search receipt archive exceeds capacity.")
            receipt_remaining = MAX_RECEIPTS-count
        return dict(observation_remaining=MAX_ROWS-used, receipt_remaining=receipt_remaining,
                    full_batch_fits=MAX_ROWS-used>=MAX_BATCH)

    def record(self,report,*,now,halted=None,discovery=None,halt_check=None,with_observations=False):
        """Optionally return the exact committed batch, including matching duplicates."""
        _permit(halted)
        if type(with_observations) is not bool:
            raise ValueError("Explicit observation selection required.")
        now=_now(now)
        rows, hashes, truncated = _report_inputs(report)
        records=[]
        seen=set()
        for lead in rows:
            p,encoded=_project(report["format"],lead,hashes,truncated)
            if _timestamp(p["retrieved_at"])>now:
                raise ValueError("future observation")
            identity=(p["source"],p["key"])
            if identity in seen:
                raise ValueError("duplicate source identity in report")
            seen.add(identity)
            records.append((*identity,p["retrieved_at"],encoded,_digest(encoded)))
        inserted=0
        self.db.execute("BEGIN IMMEDIATE")
        try:
            count=self.db.execute("SELECT COUNT(*) FROM main.scout_observations_v1").fetchone()[0]
            for source,key,stamp,payload,digest in records:
                # Compare inside SQLite rather than transferring possibly corrupt payloads.
                prior=self.db.execute("""SELECT typeof(payload)='text' AND payload=? COLLATE BINARY
                        AND typeof(payload_sha256)='text' AND payload_sha256=? COLLATE BINARY
                        FROM main.scout_observations_v1 WHERE source=? AND lead_key=? AND retrieved_at=?""",
                        (payload,digest,source,key,stamp)).fetchone()
                if prior is not None:
                    if prior!=(1,):
                        raise ValueError("conflicting observation at same retrieval time")
                    continue
                if count+inserted>=MAX_ROWS:
                    raise ArchiveCapacityError("lead archive capacity review required")
                if self.db.execute("INSERT INTO main.scout_observations_v1 VALUES (?,?,?,?,?)",
                    (source,key,stamp,payload,digest)).rowcount!=1:
                    raise ValueError("observation write suppressed")
                inserted+=1
            if discovery is not None:
                from .discovery_history import insert_receipt
                insert_receipt(self.db,discovery,report,records,inserted,now=now)
            if halt_check is not None and (not callable(halt_check) or halt_check() is not False):
                raise PermissionError("Archive commit withheld after halt.")
            self.db.execute("COMMIT")
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise
        if with_observations:
            return inserted, frozenset((source, key, digest)
                                       for source, key, _, _, digest in records)
        return inserted

    def resolve_result(self, report, index, *, now, profile=None, halted=None):
        """Resolve a displayed search row to its current, archive-backed checklist input."""
        _permit(halted)
        rows, hashes, truncated = _report_inputs(report)
        if type(index) is not int or not 0 <= index < len(rows):
            raise ValueError("Select a search result.")
        observation, encoded = _project(report["format"], rows[index], hashes, truncated)
        result = self.browse(now=now, source=observation["source"], lead_key=observation["key"],
                             profile=profile, limit=1, halted=halted)
        matches = result["leads"]
        if not matches or matches[0]["observation_sha256"] != _digest(encoded):
            raise ResultChangedError("The selected result does not match the latest saved observation.")
        return matches[0]

    def resolve_notice(self, source, notice, *, now, profile=None, expected_observation_sha256=None, halted=None):
        """Resolve an exact visible notice, optionally pinning a previously displayed observation."""
        _permit(halted)
        if type(source) is not str or type(notice) is not str:
            raise ValueError("Invalid notice identity.")
        link_for = next((link for provider, link in SOURCES.values() if provider == source), None)
        if link_for is None:
            raise ValueError("Unsupported notice source.")
        link_for(notice)
        if expected_observation_sha256 is not None and (type(expected_observation_sha256) is not str
                or not re.fullmatch(r"[0-9a-f]{64}", expected_observation_sha256)):
            raise ValueError("Invalid observation pin.")
        key = _opportunity_key(source, _notice_identity(source, notice))
        matches = self.browse(now=now, source=source, lead_key=key, profile=profile, limit=1, halted=halted)["leads"]
        if (len(matches) != 1 or matches[0]["notice_id"] != notice
                or (expected_observation_sha256 is not None
                    and matches[0]["observation_sha256"] != expected_observation_sha256)):
            raise ResultChangedError("Notice changed or unavailable. Refresh Scout history.")
        return matches[0]

    def search_history(self,*,now,limit=100,halted=None):
        from .discovery_history import read_history
        return read_history(self.db,now=now,limit=limit,halted=halted)

    def browse(self,*,now,source=None,query="",limit=100,profile=None,lead_key=None,process_id=None,
               halted=None,cycle_observations=None):
        """Project latest saved notices; optionally scope to one UK provider/OCID.

        A scoped result is never an exhaustive or compiled process history.
        All stored observations are still validated before filtering. A cycle
        brief groups its exact returns before archive entries in the bounded
        window. The ordinary historical view has no cycle preference.
        """
        _permit(halted)
        now=_now(now)
        if source is not None and (type(source) is not str or source not in {v[0] for v in SOURCES.values()}):
            raise ValueError("invalid source filter")
        if lead_key is not None and (source is None or type(lead_key) is not str or not re.fullmatch("[0-9a-f]{64}",lead_key)):
            raise ValueError("exact lookup requires source and valid lead key")
        if process_id is not None and (source not in ("uk_tender","uk_contracts")
                or type(process_id) is not str or not re.fullmatch("ocds-[A-Za-z0-9-]{1,240}",process_id)):
            raise ValueError("exact UK source and process identity required")
        if type(query) is not str or len(query)>120 or any(ord(c)<32 for c in query):
            raise ValueError("invalid search query")
        if type(limit) is not int or not 1<=limit<=100:
            raise ValueError("invalid output limit")
        if cycle_observations is not None and (type(cycle_observations) is not frozenset
                or len(cycle_observations)>MAX_ROWS):
            raise ValueError("invalid cycle observations")
        # A committed return can be older than the latest saved edition, but
        # it must still exist in this snapshot. Check before applying filters.
        pending = set(cycle_observations or ())
        # The storage cap also bounds validation and latest-per-identity projection.
        # Stream the bounded snapshot instead of retaining all encoded payloads.
        # Validate every row, including rows outside the requested output filter.
        latest: dict[tuple[str, str], dict]={}
        uk_latest: dict[tuple[str, str], datetime]={}
        uk_ties={}
        uk_adverse=set()
        process_review=ProcessIdentityReview()
        records=self.db.execute(f"""SELECT source,lead_key,retrieved_at,{bounded_payload_columns(MAX_PAYLOAD)}
            FROM main.scout_observations_v1 ORDER BY retrieved_at DESC,source,lead_key LIMIT ?""",(MAX_ROWS+1,))
        try:
            for count,(src,key,stamp,encoded,digest) in enumerate(records,1):
                if count>MAX_ROWS:
                    raise ValueError("archive exceeds configured capacity")
                encoded,digest=stored_pair(encoded,digest,error="stored observation integrity mismatch")
                p=_restore(encoded,digest)
                if (p["source"],p["key"],p["retrieved_at"])!=(src,key,stamp):
                    raise ValueError("stored identity mismatch")
                if pending:
                    pending.discard((src, key, digest))
                identity=(src,key)
                latest.setdefault(identity,p)
                process_review.observe(p)
                adverse=adverse_identity(p)
                if adverse is not None:
                    uk_adverse.add(adverse)
                # Retrieval time and the publisher's release time are different.
                # A later retrieval reporting an older release must not erase a
                # previously observed newer event or ambiguity. Re-observing
                # the same source/key at the same release time is not a tie.
                if p["ocid"] is not None:
                    # No verified equivalence between provider namespaces.
                    ocid=(src,p["ocid"])
                    released=_timestamp(p["release_date"])
                    prior=uk_latest.get(ocid)
                    if prior is None or released>prior:
                        uk_latest[ocid]=released
                        uk_ties[ocid]={identity}
                    elif released==prior:
                        uk_ties[ocid].add(identity)
        finally:
            records.close()
        if pending:
            raise ValueError("Committed cycle observations missing from the archive.")
        output=[]
        needle=query.casefold()
        for p in latest.values():
            if source is not None and p["source"]!=source:
                continue
            if lead_key is not None and p["key"]!=lead_key:
                continue
            if process_id is not None and p["ocid"]!=process_id:
                continue
            if needle not in " ".join((p["title"],p["notice_id"],p["source"],p.get("source_description_excerpt",""))).casefold():
                continue
            reasons=list(p["blockers"])+["HISTORICAL_OBSERVATION_REVALIDATION_REQUIRED"]
            stamp=_timestamp(p["retrieved_at"])
            if stamp>now:
                reasons.append("OBSERVATION_IN_FUTURE")
            elif now-stamp>MAX_AGE:
                reasons.append("OBSERVATION_STALE")
            if p["deadline"] is not None and _timestamp(p["deadline"])<=now:
                reasons.append("REPORTED_DEADLINE_PASSED")
            elif p["deadline"] is None and p["earliest_deadline_date"] is not None and date.fromisoformat(p["earliest_deadline_date"])<=now.date():
                reasons.append("REPORTED_DEADLINE_DATE_PASSED_OR_TODAY")
            if process_review.conflicts(p):
                reasons.append("UK_PROCESS_IDENTITY_CONFLICT_IN_ARCHIVE")
            if status_conflict(p,uk_adverse):
                reasons.append("UK_RELEASE_STATUS_CONFLICT_IN_ARCHIVE")
            if p["ocid"] is not None:
                scope=(p["source"],p["ocid"])
                if _timestamp(p["release_date"])<uk_latest[scope]:
                    reasons.append("LATER_UK_EVENT_IN_ARCHIVE")
                elif len(uk_ties[scope])>1:
                    reasons.append("AMBIGUOUS_UK_EVENT_IN_ARCHIVE")
            output.append(dict(p,observation_sha256=_digest(_json(p)),blockers=list(dict.fromkeys(reasons)),research_candidate=False,
                execution_eligible=False,external_authority=False,cash_exposure=None,
                todo=[dict(key=k,instruction=t,status="needs independent evidence") for k,t in (CONTRACTOR_TASKS if p["source"]=="usaspending" else CHECKS)]))
        if profile is not None:
            output=rank_history(profile,output)
        if cycle_observations is not None:
            # Partition after latest-version selection and cross-record checks.
            # An old edition returned again cannot refresh a newer saved one.
            if profile is not None:
                output=[row for row in output if row["source"] in profile["sources"]]
            returned: list[dict] = []
            archived: list[dict] = []
            for row in output:
                ref = (row["source"], row["key"], row["observation_sha256"])
                (returned if ref in cycle_observations else archived).append(row)
            output = returned + archived
        result=dict(format="nexus-scout-history-v1",scope="Historical source observations; no current eligibility or authority",
            evaluated_at=now.isoformat(),source_filter=source,profile_revision=profile_revision(profile) if profile is not None else None,
            matched=len(output),returned=min(len(output),limit),
            truncated=len(output)>limit,leads=output[:limit])
        if cycle_observations is not None:
            result["returned_latest"] = len(returned)
        if process_id is not None:
            result.update(process_filter=process_id,process_history_complete=False)
        return result
