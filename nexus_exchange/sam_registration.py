"""Offline SAM v3 public registration record inspection; no issuer authentication.

Source schema: https://open.gsa.gov/api/entity-api/ . A future authorized
transport must independently enforce public access, exact query identity,
complete response selection, trusted retrieval time and source provenance.
This function accepts one extracted record, not a complete API response.
"""
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
import re

_MAX_BYTES = 65536
_UEI = re.compile(r'[A-Z0-9]{12}')
_REQUIRED = frozenset(('ueiSAM', 'samRegistered', 'registrationStatus',
                       'publicDisplayFlag', 'exclusionStatusFlag', 'ueiStatus',
                       'purposeOfRegistrationCode', 'registrationExpirationDate',
                       'activationDate'))
_ERROR = 'Invalid, nonpublic or stale SAM registration evidence.'


def _require(condition):
    if not condition:
        raise ValueError(_ERROR)


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result)
        result[key] = value
    return result


def _constant(_value):
    raise ValueError(_ERROR)


def _date(value):
    _require(type(value) is str and len(value) == 10)
    parsed = date.fromisoformat(value)
    _require(parsed.isoformat() == value)
    return parsed


def inspect_registration(raw, *, expected_uei, observed_at, now, halted=None):
    """Return redacted research evidence, never eligibility or dispatch permission.

    Caller timestamps and bytes are untrusted claims, not an authenticated
    retrieval. A conservative 24-hour inspection window and exclusive expiry
    day are local policy, not official SAM rules. Missing or inconsistent data
    is not a finding that the entity is ineligible. No input is persisted.
    """
    if halted is not False:
        raise PermissionError('Registration inspection paused or halt unknown.')
    _require(type(expected_uei) is str and _UEI.fullmatch(expected_uei))
    _require(type(raw) is bytes and 0 < len(raw) <= _MAX_BYTES)
    for stamp in (observed_at, now):
        _require(type(stamp) is datetime and stamp.tzinfo is timezone.utc)
    _require(timedelta(0) <= now - observed_at < timedelta(days=1))
    try:
        obj = json.loads(raw.decode('utf-8'), object_pairs_hook=_pairs,
                         parse_constant=_constant)
        _require(type(obj) is dict and set(obj) == {'entityRegistration'})
        row = obj['entityRegistration']
        _require(type(row) is dict and _REQUIRED <= row.keys())
        _require(row['ueiSAM'] == expected_uei and row['publicDisplayFlag'] == 'Y')
        for key in _REQUIRED - {'registrationExpirationDate', 'activationDate'}:
            value = row[key]
            _require(value is None or (type(value) is str and len(value) <= 64))
        expiry = _date(row['registrationExpirationDate'])
        activation = _date(row['activationDate'])
        _require(activation < expiry)
    except (ValueError, UnicodeError, RecursionError, OverflowError):
        raise ValueError(_ERROR) from None
    holds = []
    for key, expected, reason in (
        ('samRegistered', 'Yes', 'REGISTRATION_UNCONFIRMED'),
        ('registrationStatus', 'Active', 'STATUS_UNCONFIRMED'),
        ('ueiStatus', 'Active', 'UEI_STATUS_UNCONFIRMED'),
        ('exclusionStatusFlag', 'N', 'EXCLUSION_REVIEW_REQUIRED'),
        ('purposeOfRegistrationCode', 'Z2', 'ALL_AWARDS_PURPOSE_UNCONFIRMED'),
    ):
        if row[key] != expected:
            holds.append(reason)
    if not activation <= observed_at.date() <= now.date() < expiry:
        holds.append('OUTSIDE_LOCAL_VALIDITY_WINDOW')
    return dict(status='REVIEW_REQUIRED' if holds else 'REPORTED_ACTIVE_ALL_AWARDS',
                holds=holds, schema='sam-v3-public-registration-record',
                evidence_sha256=sha256(raw).hexdigest(),
                observed_at=observed_at.isoformat(), inspected_at=now.isoformat(),
                issuer_authenticated=False, external_authority=False)
