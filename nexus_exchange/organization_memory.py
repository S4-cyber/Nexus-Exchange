"""Opt-in local memory of historical, unverified compiled organization claims.

Trusted single-user archive only. No raw documents, contact details, network,
source authentication, persisted eligibility or execution authority.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import re

MAX_RECEIPTS = 1000
MAX_CLAIMS = 100
MAX_PAYLOAD_BYTES = 16000
RETENTION = timedelta(days=30)


@dataclass(frozen=True, slots=True)
class ClaimReceipt:
    opportunity_key: str
    observation_sha256: str
    manifest_sha256: str
    captured_at: datetime
    claims: tuple[tuple[str, str, str], ...]
    independently_verified: bool = field(default=False, init=False)
    external_authority: bool = field(default=False, init=False)


def _digest(value):
    if type(value) is not str or not re.fullmatch('[0-9a-f]{64}', value):
        raise ValueError('INVALID_ORGANIZATION_DIGEST')
    return value


def _stamp(now):
    if type(now) is not datetime or now.utcoffset() is None:
        raise ValueError('AWARE_ORGANIZATION_TIME_REQUIRED')
    return now.astimezone(timezone.utc).isoformat(timespec='microseconds')


def _encode_claims(claims):
    if type(claims) is not tuple or len(claims) > MAX_CLAIMS:
        raise ValueError('INVALID_ORGANIZATION_CLAIMS')
    seen = set()
    for claim in claims:
        if type(claim) is not tuple or len(claim) != 3:
            raise ValueError('INVALID_ORGANIZATION_CLAIM')
        key, scheme, role = claim
        _digest(key)
        if (type(scheme) is not str or not re.fullmatch('[A-Z0-9][A-Z0-9_-]{0,63}', scheme)
                or type(role) is not str or role not in ('buyer', 'supplier') or key in seen):
            raise ValueError('INVALID_ORGANIZATION_CLAIM')
        seen.add(key)
    payload = json.dumps(sorted(claims, key=lambda c: (c[2], c[0])), separators=(',', ':'))
    if len(payload.encode()) > MAX_PAYLOAD_BYTES:
        raise ValueError('ORGANIZATION_PAYLOAD_TOO_LARGE')
    return payload


def _decode_claims(payload, digest):
    if (type(payload) is not str or len(payload.encode()) > MAX_PAYLOAD_BYTES
            or sha256(payload.encode()).hexdigest() != _digest(digest)):
        raise ValueError('INVALID_STORED_ORGANIZATION_CLAIMS')
    try:
        data = json.loads(payload)
        if type(data) is not list or any(type(row) is not list for row in data):
            raise ValueError('invalid claim rows')
        claims = tuple(tuple(row) for row in data)
        if _encode_claims(claims) != payload:
            raise ValueError('noncanonical claims')
    except (ValueError, RecursionError) as exc:
        raise ValueError('INVALID_STORED_ORGANIZATION_CLAIMS') from exc
    return claims


def _guard(archive, now, approved, halted):
    if halted is not False or approved is not True:
        raise PermissionError('ORGANIZATION_MEMORY_CONSENT_REQUIRED_OR_HALTED')
    from .governor import Action, decide
    if not decide(Action.RESEARCH_LOCAL, halted=halted).allowed:
        raise PermissionError('ORGANIZATION_MEMORY_RESEARCH_DENIED')
    from .opportunity_archive import OpportunityArchive
    if type(archive) is not OpportunityArchive:
        raise ValueError('INVALID_ORGANIZATION_ARCHIVE')
    return _stamp(now)


def _exists(db):
    return db.execute("SELECT 1 FROM main.sqlite_master WHERE type='table' AND name='organization_claims_v1'").fetchone() is not None


def _receipt_hash(key, manifest, observation, captured, payload, claims_digest):
    return sha256(json.dumps([key, manifest, observation, captured, payload, claims_digest],
                             separators=(',', ':')).encode()).hexdigest()


def _read(db, key, manifest):
    if not _exists(db):
        return None
    rows = db.execute('''SELECT
        CASE WHEN typeof(observation_sha256)='text' AND length(CAST(observation_sha256 AS BLOB))=64 THEN observation_sha256 END,
        CASE WHEN typeof(captured_at)='text' AND length(CAST(captured_at AS BLOB))=32 THEN captured_at END,
        CASE WHEN typeof(claims_json)='text' AND length(CAST(claims_json AS BLOB))<=?
            THEN claims_json ELSE NULL END,
        CASE WHEN typeof(claims_sha256)='text' AND length(CAST(claims_sha256 AS BLOB))=64 THEN claims_sha256 END,
        CASE WHEN typeof(receipt_sha256)='text' AND length(CAST(receipt_sha256 AS BLOB))=64 THEN receipt_sha256 END
        FROM main.organization_claims_v1 WHERE opportunity_key COLLATE BINARY=?
        AND manifest_sha256 COLLATE BINARY=? LIMIT 2''',
        (MAX_PAYLOAD_BYTES, key, manifest)).fetchall()
    if not rows:
        return None
    if len(rows) != 1:
        raise ValueError('INVALID_ORGANIZATION_RECEIPT_SCOPE')
    observation, captured, payload, claims_digest, receipt_digest = rows[0]
    _digest(observation)
    if type(captured) is not str or len(captured) != 32:
        raise ValueError('INVALID_STORED_ORGANIZATION_TIME')
    instant = datetime.fromisoformat(captured)
    if _stamp(instant) != captured:
        raise ValueError('INVALID_STORED_ORGANIZATION_TIME')
    claims = _decode_claims(payload, claims_digest)
    if _receipt_hash(key, manifest, observation, captured, payload, claims_digest) != _digest(receipt_digest):
        raise ValueError('INVALID_STORED_ORGANIZATION_RECEIPT')
    return ClaimReceipt(key, observation, manifest, instant, claims)


def _fresh(receipt, now):
    return timedelta(0) <= now - receipt.captured_at < RETENTION


def retain_compiled_claims(raw, *, opportunity_key, archive, now, approved=None, halted=None,
                           expected_manifest_sha256=None, expected_observation_sha256=None,
                           halt_check=None):
    """Explicitly retain a minimal claim receipt after exact archive comparison.

    Consent and time are supplied by a trusted caller, not a source manifest.
    Existing receipts never extend their retention period on replay. Optional
    paired preview digests bind a caller-reviewed source and observation. A
    trusted live halt callback is checked again before mutation and commit.
    """
    def check():
        stamp = _guard(archive, now, approved, halted)
        if halt_check is not None and halt_check() is not False:
            raise PermissionError('ORGANIZATION_MEMORY_CONSENT_REQUIRED_OR_HALTED')
        return stamp

    stamp = check()
    _digest(opportunity_key)
    pinned = expected_manifest_sha256 is not None or expected_observation_sha256 is not None
    if pinned:
        _digest(expected_manifest_sha256)
        _digest(expected_observation_sha256)
    from .ocds_parties import inspect_archived_organizations
    db = archive.db
    db.execute('BEGIN IMMEDIATE')
    try:
        check()
        review = inspect_archived_organizations(raw, opportunity_key=opportunity_key,
            archive=archive, now=now, halted=halted)
        manifest = _digest(review.manifest_sha256)
        observation = _digest(review.archive_observation_sha256)
        if pinned and (manifest, observation) != (expected_manifest_sha256, expected_observation_sha256):
            raise ValueError('ORGANIZATION_RETENTION_PREVIEW_CHANGED')
        payload = _encode_claims(tuple((c.organization_key, c.scheme, c.role) for c in review.claims))
        claims_digest = sha256(payload.encode()).hexdigest()
        check()
        objects = db.execute("SELECT name,type FROM main.sqlite_master WHERE name COLLATE NOCASE='organization_claims_v1'").fetchall()
        if objects and objects != [('organization_claims_v1', 'table')]:
            raise ValueError('INVALID_ORGANIZATION_MEMORY_SCHEMA')
        db.execute('''CREATE TABLE IF NOT EXISTS main.organization_claims_v1 (
            opportunity_key TEXT NOT NULL, manifest_sha256 TEXT NOT NULL,
            observation_sha256 TEXT NOT NULL, captured_at TEXT NOT NULL,
            claims_json TEXT NOT NULL, claims_sha256 TEXT NOT NULL, receipt_sha256 TEXT NOT NULL,
            PRIMARY KEY(opportunity_key, manifest_sha256))''')
        for schema in ('main', 'temp'):
            if db.execute(f"SELECT 1 FROM {schema}.sqlite_master WHERE type='trigger' AND tbl_name COLLATE NOCASE='organization_claims_v1' LIMIT 1").fetchone():
                raise ValueError('ORGANIZATION_MEMORY_TRIGGER_REJECTED')
        prior = _read(db, opportunity_key, manifest)
        claims = _decode_claims(payload, claims_digest)
        if prior is not None:
            if (prior.observation_sha256 != observation or prior.claims != claims
                    or not _fresh(prior, now)):
                raise ValueError('ORGANIZATION_RECEIPT_CONFLICT_OR_EXPIRED')
            receipt = prior
        else:
            count = db.execute('SELECT COUNT(*) FROM (SELECT 1 FROM main.organization_claims_v1 LIMIT ?)',
                               (MAX_RECEIPTS,)).fetchone()[0]
            if count >= MAX_RECEIPTS:
                raise ValueError('ORGANIZATION_MEMORY_CAPACITY_REVIEW_REQUIRED')
            digest = _receipt_hash(opportunity_key, manifest, observation, stamp, payload, claims_digest)
            check()
            changes = db.total_changes
            inserted = db.execute('''INSERT INTO main.organization_claims_v1
                (opportunity_key, manifest_sha256, observation_sha256, captured_at,
                 claims_json, claims_sha256, receipt_sha256) VALUES (?, ?, ?, ?, ?, ?, ?)''',
                (opportunity_key, manifest, observation, stamp, payload, claims_digest, digest)).rowcount
            receipt = ClaimReceipt(opportunity_key, observation, manifest,
                                   datetime.fromisoformat(stamp), claims)
            if inserted != 1 or db.total_changes - changes != 1 or _read(db, opportunity_key, manifest) != receipt:
                raise ValueError('ORGANIZATION_RETENTION_VERIFICATION_FAILED')
        check()
        db.execute('COMMIT')
        return receipt
    except BaseException:
        if db.in_transaction:
            db.execute('ROLLBACK')
        raise


def recall_compiled_claims(*, archive, opportunity_key, manifest_sha256, now, approved=None, halted=None):
    """Return only a fresh receipt still bound to the latest exact release observation.

    Missing, expired and superseded receipts are unavailable; no stored authority
    or eligibility is ever returned. Read in a single SQLite snapshot.
    """
    _guard(archive, now, approved, halted)
    _digest(opportunity_key)
    _digest(manifest_sha256)
    from .opportunity_archive import _encode
    db = archive.db
    own_transaction = not db.in_transaction
    if own_transaction:
        db.execute('BEGIN')
    try:
        receipt = _read(db, opportunity_key, manifest_sha256)
        if receipt is not None and _fresh(receipt, now):
            rows = archive.history_for(opportunity_key, now=now, limit=1)
            if (len(rows) != 1 or sha256(_encode(rows[0].observation)[2].encode()).hexdigest()
                    != receipt.observation_sha256):
                receipt = None
        else:
            receipt = None
        if own_transaction:
            db.execute('COMMIT')
        return receipt
    except BaseException:
        if own_transaction and db.in_transaction:
            db.execute('ROLLBACK')
        raise


def purge_expired_claims(*, archive, now, approved=None, halted=None):
    """Explicit logical deletion of expired receipts; no observation deletion."""
    _guard(archive, now, approved, halted)
    cutoff = _stamp(now - RETENTION)
    db = archive.db
    db.execute('BEGIN IMMEDIATE')
    try:
        deleted = (db.execute('DELETE FROM main.organization_claims_v1 WHERE captured_at<=?',
                              (cutoff,)).rowcount if _exists(db) else 0)
        db.execute('COMMIT')
        return deleted
    except BaseException:
        if db.in_transaction:
            db.execute('ROLLBACK')
        raise


def revoke_compiled_claims(*, archive, opportunity_key, manifest_sha256, now,
                           approved=None, halted=None):
    """Explicitly delete one exact retained receipt, even if stale or corrupt.

    No source re-read, observation deletion, schema creation, or authority grant.
    Returns 1 if removed or 0 if absent. This is logical deletion only.
    """
    _guard(archive, now, approved, halted)
    _digest(opportunity_key)
    _digest(manifest_sha256)
    from .organization_memory_write import revoke_exact
    return revoke_exact(archive.db, opportunity_key, manifest_sha256,
                        check_active=lambda: _guard(archive, now, approved, halted))


def list_claim_receipt_keys(*, archive, now, approved=None, halted=None):
    """List bounded local deletion handles, not validated or recallable claims.

    Includes expired, superseded and corrupt-payload receipts so the owner can
    identify exact deletion targets. No payload reads or schema creation.
    """
    _guard(archive, now, approved, halted)
    db = archive.db
    own_transaction = not db.in_transaction
    if own_transaction:
        db.execute('BEGIN')
    try:
        rows = db.execute('''SELECT
            CASE WHEN typeof(opportunity_key)='text' AND length(CAST(opportunity_key AS BLOB))=64 THEN opportunity_key END,
            CASE WHEN typeof(manifest_sha256)='text' AND length(CAST(manifest_sha256 AS BLOB))=64 THEN manifest_sha256 END
            FROM main.organization_claims_v1 ORDER BY opportunity_key, manifest_sha256 LIMIT ?''',
            (MAX_RECEIPTS + 1,)).fetchall() if _exists(db) else []
        if len(rows) > MAX_RECEIPTS:
            raise ValueError('ORGANIZATION_MEMORY_CAPACITY_REVIEW_REQUIRED')
        result = tuple((_digest(key), _digest(manifest)) for key, manifest in rows)
        if len(set(result)) != len(result):
            raise ValueError('INVALID_ORGANIZATION_RECEIPT_KEYS')
        if own_transaction:
            db.execute('COMMIT')
        return result
    except BaseException:
        if own_transaction and db.in_transaction:
            db.execute('ROLLBACK')
        raise
