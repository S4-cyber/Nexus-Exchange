"""Optional local QA attempt journal; never an authorization or dispatch API.

The caller owns a trusted, private SQLite connection and independently obtains
review pins and verdicts. This journal is not authenticated or rollback-proof.
"""
from dataclasses import asdict, replace
import hashlib
import json
import re
import sqlite3

from nexus_exchange.agent_handoff import (AgentHandoff, MAX_ATTEMPTS, NextStep,
    handoff_sha256, parse_handoff, review_verified_handoff)

_RETRYABLE = {NextStep.RETRY.value, NextStep.NEEDS_EVIDENCE.value}
_DIGEST = re.compile(r'[0-9a-f]{64}\Z')


def _require_idle(db):
    if type(db) is not sqlite3.Connection or db.in_transaction:
        raise ValueError('idle trusted SQLite connection required')
    if db.row_factory is not None or db.text_factory is not str:
        raise ValueError('default SQLite row and text factories required')


def initialize(db):
    """Explicit schema setup on a dedicated local journal connection."""
    _require_idle(db)
    db.execute('''CREATE TABLE IF NOT EXISTS handoff_reviews_v1 (
        task_id TEXT NOT NULL, attempt INTEGER NOT NULL CHECK(attempt BETWEEN 1 AND 3),
        scope_sha256 TEXT NOT NULL, handoff_sha256 TEXT NOT NULL, review_sha256 TEXT NOT NULL,
        next_step TEXT NOT NULL CHECK(next_step IN ('ADVANCE','RETRY','NEEDS_EVIDENCE','ESCALATE')),
        PRIMARY KEY(task_id, attempt))''')


def record_review(db, handoff, *, verdict, expected_handoff_sha256,
                  expected_evidence_sha256, evidence_artifacts):
    """Atomically consume one sequential QA attempt; replays never return ADVANCE.

    A valid held review consumes an attempt. New objectives need new task IDs.
    Only digests, the task ID, attempt and outcome are retained, not artifacts.
    No external side effects, reviewer authentication or semantic proof.
    """
    _require_idle(db)
    if type(handoff) is not AgentHandoff:
        raise ValueError('invalid handoff')
    handoff = parse_handoff(asdict(handoff))
    if (type(expected_evidence_sha256) is not dict or len(expected_evidence_sha256) > 16
            or type(evidence_artifacts) is not dict or len(evidence_artifacts) > 16):
        raise ValueError('bounded review mappings required')
    pins, artifacts = expected_evidence_sha256.copy(), evidence_artifacts.copy()
    result = review_verified_handoff(handoff, verdict=verdict,
        expected_handoff_sha256=expected_handoff_sha256,
        expected_evidence_sha256=pins, evidence_artifacts=artifacts)
    scope = handoff_sha256(replace(handoff, attempt=1))
    actual = handoff_sha256(handoff)
    payload = json.dumps(dict(handoff=actual, expected=expected_handoff_sha256,
        pins=pins, artifacts={k: hashlib.sha256(v).hexdigest() for k,v in artifacts.items()},
        verdict=verdict, outcome=result.value), sort_keys=True,
        ensure_ascii=True, separators=(',', ':')).encode('ascii')
    receipt = hashlib.sha256(b'nexus-handoff-review-v1\0' + payload).hexdigest()
    db.execute('BEGIN IMMEDIATE')
    try:
        rows = db.execute('SELECT attempt, scope_sha256, handoff_sha256, review_sha256, next_step '
                          'FROM handoff_reviews_v1 WHERE task_id=? ORDER BY attempt LIMIT 4',
                          (handoff.task_id,)).fetchall()
        if len(rows) >= MAX_ATTEMPTS or handoff.attempt != len(rows) + 1:
            raise ValueError('attempt already consumed or out of sequence')
        for index, row in enumerate(rows, 1):
            attempt, old_scope, old_handoff, old_review, step = row
            if (type(attempt) is not int or attempt != index or old_scope != scope
                    or type(old_handoff) is not str or not _DIGEST.fullmatch(old_handoff)
                    or type(old_review) is not str or not _DIGEST.fullmatch(old_review)
                    or step not in _RETRYABLE):
                raise ValueError('terminal or inconsistent review history')
        db.execute('INSERT INTO handoff_reviews_v1 VALUES (?,?,?,?,?,?)',
                   (handoff.task_id, handoff.attempt, scope, actual, receipt, result.value))
        db.execute('COMMIT')
    except BaseException:
        if db.in_transaction:
            db.execute('ROLLBACK')
        raise
    return result
