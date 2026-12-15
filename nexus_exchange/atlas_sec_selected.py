"""Guarded local SEC comparison bound to one freshly recalled Atlas receipt."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import re

from .atlas_memory_recall import review_claim_receipt
from .atlas_sec_evidence import SCHEME, review_sec_claim
from .deliverable_files import read_selected_csv
from .digital_deliverable import JSON_SOURCE
from .organization_memory import ClaimReceipt, RETENTION
from .sec_company import normalize_cik


def _validate_claim_scope(selected_receipt, organization_key, declared_cik):
    """Validate exact declared identity without reading an archive or granting consent."""
    if type(selected_receipt) is not ClaimReceipt:
        raise ValueError('ATLAS_SEC_RECEIPT_REQUIRED')
    for digest in (selected_receipt.opportunity_key, selected_receipt.manifest_sha256,
                   selected_receipt.observation_sha256, organization_key):
        if type(digest) is not str or not re.fullmatch('[0-9a-f]{64}', digest):
            raise ValueError('INVALID_ORGANIZATION_DIGEST')
    normalize_cik(declared_cik)
    expected = sha256(json.dumps([SCHEME, declared_cik], ensure_ascii=True,
                                 separators=(',', ':')).encode()).hexdigest()
    if (expected != organization_key or type(selected_receipt.claims) is not tuple
            or not 1 <= len(selected_receipt.claims) <= 100
            or sum(type(claim) is tuple and len(claim) == 3 and claim[0] == organization_key
                   for claim in selected_receipt.claims) != 1
            or not any((organization_key, SCHEME, role) in selected_receipt.claims
                       for role in ('buyer', 'supplier'))):
        raise ValueError('ATLAS_SEC_CLAIM_SCOPE_MISMATCH')
    return next(role for role in ('buyer', 'supplier')
                if (organization_key, SCHEME, role) in selected_receipt.claims)


def _review_bound_receipt(*, compiled_archive_path, selected_receipt,
                          organization_key, declared_cik, approved, halt_check,
                          clock, perform):
    """Bracket one trusted read operation with fresh, exact receipt snapshots."""
    def active():
        if approved is not True or halt_check() is not False:
            raise PermissionError('ATLAS_IDENTITY_REVIEW_DENIED')

    def instant():
        now = datetime.now(timezone.utc) if clock is None else clock()
        if type(now) is not datetime or now.utcoffset() is None:
            raise ValueError('ATLAS_IDENTITY_TIME_REQUIRED')
        return now.astimezone(timezone.utc)

    active()
    if compiled_archive_path is None:
        raise ValueError('ATLAS_SEC_RECEIPT_REQUIRED')
    _validate_claim_scope(selected_receipt, organization_key, declared_cik)

    def fresh(now):
        active()
        captured = selected_receipt.captured_at
        if (type(captured) is not datetime or captured.utcoffset() is None
                or not timedelta(0) <= now - captured < RETENTION):
            raise ValueError('ATLAS_SEC_RECEIPT_UNAVAILABLE_OR_CHANGED')
        current = review_claim_receipt(compiled_archive_path=compiled_archive_path,
            opportunity_key=selected_receipt.opportunity_key,
            manifest_sha256=selected_receipt.manifest_sha256, approved=True,
            halt_check=halt_check, clock=lambda: now)
        active()
        if type(current) is not ClaimReceipt or current != selected_receipt:
            raise ValueError('ATLAS_SEC_RECEIPT_UNAVAILABLE_OR_CHANGED')
        return current

    start = instant()
    receipt = fresh(start)
    result, evidence_time = perform(receipt, start, instant, active)
    active()
    finish = instant()
    if not start <= evidence_time <= finish:
        raise ValueError('ATLAS_SEC_CLOCK_REGRESSION')
    fresh(finish)
    # A slow final recall must not publish expired or time-regressed evidence.
    published = instant()
    if published < finish:
        raise ValueError('ATLAS_SEC_CLOCK_REGRESSION')
    if not timedelta(0) <= published - receipt.captured_at < RETENTION:
        raise ValueError('ATLAS_SEC_RECEIPT_UNAVAILABLE_OR_CHANGED')
    active()
    return result


def review_selected_sec_evidence(path, *, compiled_archive_path, selected_receipt,
                                 organization_key, declared_cik, approved=None,
                                 halt_check, clock=None):
    """Compare one selected local JSON (256 KiB cap) without writing anything.

    The trusted UI must supply the exact previously recalled receipt, explicit
    consent and current halt/busy predicate. Fresh read-only snapshots bracket
    the file read and comparison. This is historical review, not an atomic
    guarantee against later archive changes or authentication of the SEC file.
    """
    def perform(receipt, start, _instant, active):
        raw = read_selected_csv(path, halted=False, halt_check=halt_check, source_format=JSON_SOURCE)
        active()
        result = review_sec_claim(opportunity_key=receipt.opportunity_key,
            manifest_sha256=receipt.manifest_sha256, observation_sha256=receipt.observation_sha256,
            claims=receipt.claims, organization_key=organization_key, declared_cik=declared_cik,
            raw=raw, now=start, approved=True, halt_check=halt_check)
        return result, start

    return _review_bound_receipt(compiled_archive_path=compiled_archive_path,
        selected_receipt=selected_receipt, organization_key=organization_key,
        declared_cik=declared_cik, approved=approved, halt_check=halt_check,
        clock=clock, perform=perform)
