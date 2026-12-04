"""Bounded shared candidate lessons, protected at rest by the existing DPAPI vault.

Only trusted owner-side code may supply the role, scope, clock and authorization
callbacks. Serialize cooperating writers. Notes are untrusted data, not commands,
verified evidence, training approval or authority. No network or plaintext fallback.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import tempfile
import unicodedata

from . import account_vault as vault

KIND = 'shared-knowledge-v1'
MAX_LESSONS = 16
MAX_NOTE_BYTES = 1024
RETENTION = timedelta(days=90)
_ROLES = ('scout', 'council', 'operator')
_OUTCOMES = ('success', 'failure', 'partial')
_ID = re.compile(r'[0-9a-f]{64}')
_FIELDS = {'scope', 'task_id', 'origin', 'evidence_sha256', 'outcome', 'note'}


@dataclass(frozen=True, slots=True)
class LessonCandidate:
    lesson_id: str = field(repr=False)
    scope: str = field(repr=False)
    task_id: str = field(repr=False)
    origin: str
    evidence_sha256: str = field(repr=False)
    outcome: str
    note: str = field(repr=False)
    saved_at: datetime
    candidate_only: bool = field(default=True, init=False)
    external_authority: bool = field(default=False, init=False)


def _pin(value):
    if type(value) is not str or not _ID.fullmatch(value):
        raise ValueError('KNOWLEDGE_INVALID_REFERENCE')
    return value


def _utc(now):
    if type(now) is not datetime or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('KNOWLEDGE_INVALID_CLOCK')
    return now.astimezone(timezone.utc)


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(',', ':')).encode('utf-8')


def _validate(data):
    if type(data) is not dict or set(data) != _FIELDS:
        raise ValueError('KNOWLEDGE_INVALID_LESSON')
    for key in ('scope', 'task_id', 'evidence_sha256'):
        _pin(data[key])
    if (type(data['origin']) is not str or data['origin'] not in _ROLES or
            type(data['outcome']) is not str or data['outcome'] not in _OUTCOMES):
        raise ValueError('KNOWLEDGE_INVALID_LESSON')
    note = data['note']
    if (type(note) is not str or not 1 <= len(note) <= MAX_NOTE_BYTES or not note.strip() or
            any(unicodedata.category(c) in ('Cc', 'Cf', 'Cs') and c not in '\n\t' for c in note)):
        raise ValueError('KNOWLEDGE_INVALID_NOTE')
    if len(note.encode('utf-8')) > MAX_NOTE_BYTES:
        raise ValueError('KNOWLEDGE_INVALID_NOTE')
    return sha256(_json(data)).hexdigest()


def _guard(role, scope, operation, approved, authorize, halt_check):
    if type(role) is not str or role not in _ROLES:
        raise ValueError('KNOWLEDGE_INVALID_ROLE')
    _pin(scope)
    denied = False

    def check():
        nonlocal denied
        if not denied:
            try:
                denied = not (approved is True and halt_check() is False and
                              authorize(role, scope, operation) is True and halt_check() is False)
            except Exception:
                denied = True
        if denied:
            raise PermissionError('KNOWLEDGE_NOT_AUTHORIZED')
    check()
    return check


class KnowledgeVault:
    """Initial bounded shared-store candidate; not a scalable media vault.

    Exact project scope and role/action checks; 90-day recall limit. Only expired
    records in the authorized scope may be reclaimed by remember. No implicit
    cross-scope eviction. Trusted single writer, best-effort compare-before-replace;
    no atomic revocation, anti-rollback or guaranteed secure deletion.
    """
    def __init__(self, directory):
        self.path = Path(directory) / 'shared-knowledge.dpapi'

    def _load(self, now, check):
        check()
        raw = vault._read_record(self.path)
        check()
        if raw is None:
            return None, []
        value = vault._decode_record(vault._crypt(raw, False), KIND)
        check()
        if set(value) != {'items'} or type(value['items']) is not list or len(value['items']) > MAX_LESSONS:
            raise ValueError('KNOWLEDGE_INVALID_RECORD')
        seen = set()
        for row in value['items']:
            if type(row) is not dict or set(row) != {'data', 'lesson_id', 'saved_at'}:
                raise ValueError('KNOWLEDGE_INVALID_RECORD')
            key = _validate(row['data'])
            try:
                stamp = _utc(datetime.fromisoformat(row['saved_at']))
                if (key != row['lesson_id'] or key in seen or stamp > now or
                        stamp.isoformat() != row['saved_at']):
                    raise ValueError
            except (ValueError, TypeError, OverflowError):
                raise ValueError('KNOWLEDGE_INVALID_RECORD') from None
            seen.add(key)
        check()
        return raw, value['items']

    def _write(self, previous, items, check):
        check()
        payload = vault._record_bytes(_json(dict(kind=KIND, value=dict(items=items))))
        encrypted = vault._record_bytes(vault._crypt(payload, True))
        check()
        temp = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as handle:
                temp = Path(handle.name)
                handle.write(encrypted)
                handle.flush()
                os.fsync(handle.fileno())
            if vault._read_record(self.path) != previous:
                raise ValueError('KNOWLEDGE_RECORD_CHANGED')
            check()
            os.replace(temp, self.path)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
        check()

    @staticmethod
    def _fresh(row, now):
        return now - datetime.fromisoformat(row['saved_at']) < RETENTION

    def remember(self, *, role, scope, task_id, evidence_sha256, outcome, note, now,
                 approved=None, authorize=None, halt_check=None):
        check = _guard(role, scope, 'remember', approved, authorize, halt_check)
        now = _utc(now)
        data = dict(scope=scope, task_id=task_id, origin=role, evidence_sha256=evidence_sha256,
                    outcome=outcome, note=note)
        key = _validate(data)
        raw, rows = self._load(now, check)
        kept = [row for row in rows if row['data']['scope'] != scope or self._fresh(row, now)]
        if any(row['lesson_id'] == key for row in kept):
            check()
            return key
        if len(kept) >= MAX_LESSONS:
            raise ValueError('KNOWLEDGE_CAPACITY_REACHED')
        kept.append(dict(data=data, lesson_id=key, saved_at=now.isoformat()))
        self._write(raw, kept, check)
        return key

    def recall(self, *, role, scope, now, approved=None, authorize=None, halt_check=None):
        check = _guard(role, scope, 'recall', approved, authorize, halt_check)
        now = _utc(now)
        _, rows = self._load(now, check)
        result = tuple(LessonCandidate(lesson_id=row['lesson_id'],
                       saved_at=datetime.fromisoformat(row['saved_at']), **row['data'])
                       for row in rows if row['data']['scope'] == scope and self._fresh(row, now))
        check()
        return result

    def forget(self, *, role, scope, lesson_id, now, approved=None, authorize=None, halt_check=None):
        check = _guard(role, scope, 'forget', approved, authorize, halt_check)
        _pin(lesson_id)
        raw, rows = self._load(_utc(now), check)
        kept = [row for row in rows if not (row['data']['scope'] == scope and row['lesson_id'] == lesson_id)]
        if len(kept) == len(rows):
            check()
            return False
        self._write(raw, kept, check)
        return True
