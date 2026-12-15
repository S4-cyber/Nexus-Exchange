"""Explicit local draft retention, never a provider inbox or dispatch authority.

The trusted desktop must serialize writers and validate draft/recipient linkage
before calling. DPAPI protects data at rest for the current Windows user, not
against arbitrary code running as that user. No live mail is retrieved or sent.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import tempfile

from . import account_vault as vault

KIND = 'diplomat-drafts-v1'
MAX_DRAFTS = 8
MAX_BODY = 4096
RETENTION = timedelta(days=30)
_ID = re.compile(r'[0-9a-f]{64}')
_FIELDS = {'draft_id', 'recipient_id', 'body', 'saved_at'}


@dataclass(frozen=True, slots=True)
class RetainedDraft:
    draft_id: str = field(repr=False)
    recipient_id: str = field(repr=False)
    body: str = field(repr=False)
    saved_at: datetime
    external_authority: bool = field(default=False, init=False)
    delivery_verified: bool = field(default=False, init=False)


def _permit(approved, halt_check):
    try:
        active = approved is True and halt_check() is False
    except Exception:
        active = False
    if not active:
        raise PermissionError('DIPLOMAT_ARCHIVE_NOT_AUTHORIZED')


def _clock(now):
    if type(now) is not datetime or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('DIPLOMAT_ARCHIVE_INVALID_CLOCK')
    return now.astimezone(timezone.utc)


def _scope(draft_id, recipient_id):
    if any(type(value) is not str or not _ID.fullmatch(value)
           for value in (draft_id, recipient_id)):
        raise ValueError('DIPLOMAT_ARCHIVE_INVALID_SCOPE')
    return draft_id, recipient_id


def _body(body):
    if (type(body) is not str or not 1 <= len(body) <= MAX_BODY or
            not body.strip() or any(ord(c) < 32 and c not in '\n\r\t' for c in body)):
        raise ValueError('DIPLOMAT_ARCHIVE_INVALID_BODY')
    try:
        if len(body.encode('utf-8')) > MAX_BODY:
            raise ValueError('DIPLOMAT_ARCHIVE_INVALID_BODY')
    except UnicodeError:
        raise ValueError('DIPLOMAT_ARCHIVE_INVALID_BODY') from None
    return body


class DraftArchive:
    """One fixed encrypted file, max eight immutable local draft snapshots.

    Exact-scope recall; 30-day expiry blocks reads. Forget/prune rewrite the
    current encrypted file; no promise of secure erasure or automatic purge.
    Compare-before-replace is best effort, not atomic CAS or rollback defense.
    Caller owns clock, directory, consent and single-writer serialization.
    """
    def __init__(self, directory):
        self.path = Path(directory) / 'diplomat-drafts.dpapi'

    def _load(self, now, approved, halt_check):
        _permit(approved, halt_check)
        raw = vault._read_record(self.path)
        _permit(approved, halt_check)
        if raw is None:
            return None, []
        value = vault._decode_record(vault._crypt(raw, False), KIND)
        if set(value) != {'items'} or type(value['items']) is not list or len(value['items']) > MAX_DRAFTS:
            raise ValueError('DIPLOMAT_ARCHIVE_INVALID_RECORD')
        seen = set()
        for item in value['items']:
            if type(item) is not dict or set(item) != _FIELDS:
                raise ValueError('DIPLOMAT_ARCHIVE_INVALID_RECORD')
            key = _scope(item['draft_id'], item['recipient_id'])
            _body(item['body'])
            try:
                stamp = _clock(datetime.fromisoformat(item['saved_at']))
                if stamp.isoformat() != item['saved_at'] or stamp > now or key in seen:
                    raise ValueError
            except (ValueError, TypeError, OverflowError):
                raise ValueError('DIPLOMAT_ARCHIVE_INVALID_RECORD') from None
            seen.add(key)
        _permit(approved, halt_check)
        return raw, value['items']

    def _write(self, previous, items, approved, halt_check):
        _permit(approved, halt_check)
        payload = vault._record_bytes(json.dumps(dict(kind=KIND, value=dict(items=items)),
            ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8'))
        encrypted = vault._record_bytes(vault._crypt(payload, True))
        _permit(approved, halt_check)
        temp = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as handle:
                temp = Path(handle.name)
                handle.write(encrypted)
                handle.flush()
                os.fsync(handle.fileno())
            if vault._read_record(self.path) != previous:
                raise ValueError('DIPLOMAT_ARCHIVE_CHANGED')
            _permit(approved, halt_check)
            os.replace(temp, self.path)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)

    def save(self, draft_id, recipient_id, body, *, now, approved=None, halt_check=None):
        _permit(approved, halt_check)
        key = _scope(draft_id, recipient_id)
        now = _clock(now)
        _body(body)
        raw, items = self._load(now, approved, halt_check)
        if len(items) >= MAX_DRAFTS or any((i['draft_id'], i['recipient_id']) == key for i in items):
            raise ValueError('DIPLOMAT_ARCHIVE_DUPLICATE_OR_FULL')
        items.append(dict(draft_id=draft_id, recipient_id=recipient_id, body=body, saved_at=now.isoformat()))
        self._write(raw, items, approved, halt_check)

    def recall(self, draft_id, recipient_id, *, now, approved=None, halt_check=None):
        _permit(approved, halt_check)
        key = _scope(draft_id, recipient_id)
        now = _clock(now)
        _, items = self._load(now, approved, halt_check)
        _permit(approved, halt_check)
        for item in items:
            if (item['draft_id'], item['recipient_id']) == key:
                stamp = datetime.fromisoformat(item['saved_at'])
                if now - stamp < RETENTION:
                    return RetainedDraft(draft_id, recipient_id, item['body'], stamp)
        return None

    def forget(self, draft_id, recipient_id, *, now, approved=None, halt_check=None):
        _permit(approved, halt_check)
        key = _scope(draft_id, recipient_id)
        raw, items = self._load(_clock(now), approved, halt_check)
        kept = [i for i in items if (i['draft_id'], i['recipient_id']) != key]
        if len(kept) == len(items):
            return False
        self._write(raw, kept, approved, halt_check)
        return True

    def prune(self, *, now, approved=None, halt_check=None):
        _permit(approved, halt_check)
        now = _clock(now)
        raw, items = self._load(now, approved, halt_check)
        kept = [i for i in items if now - datetime.fromisoformat(i['saved_at']) < RETENTION]
        removed = len(items) - len(kept)
        if removed:
            self._write(raw, kept, approved, halt_check)
        return removed
