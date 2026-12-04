"""Match supplied evidence record bytes to an independently pinned policy.

Owner-side, read-only declaration check. Does not authenticate records, inspect
resolved DLL bytes, verify policy graph, or reproduce Windows loader behavior.
Run alongside (not instead of) the existing static dependency review.
"""
from dataclasses import dataclass, field
from hashlib import sha256
import json
import re

MAX_POLICY_BYTES = 65536
MAX_RECORD_BYTES = 32768
MAX_RECORDS = 512
MAX_TOTAL_BYTES = 2 * 1024**2
_HASH = re.compile(r'[0-9a-f]{64}')
_REV = re.compile(r'[0-9a-f]{40}')
_BUILD = re.compile(r'10\.0\.[0-9]{1,6}\.[0-9]{1,6}')
_DLL = re.compile(r'[a-z0-9][a-z0-9_.-]{0,122}\.dll')
_DEVICE = re.compile(r'(?:con|prn|aux|nul|com[0-9]|lpt[0-9])', re.I)


@dataclass(frozen=True, slots=True)
class DependencyEvidenceInspection:
    policy_sha256: str
    runtime_sha256: str
    model_manifest_sha256: str
    revision: str
    windows_build: str
    record_count: int
    total_bytes: int
    policy_graph_verified: bool = field(default=False, init=False)
    loader_verified: bool = field(default=False, init=False)
    binary_bytes_verified: bool = field(default=False, init=False)
    evidence_authenticated: bool = field(default=False, init=False)
    execution_authority: bool = field(default=False, init=False)
    external_authority: bool = field(default=False, init=False)


def _match(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def _dll(value):
    return _match(_DLL, value) and not _DEVICE.fullmatch(value.split('.')[0])


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError('DEPENDENCY_EVIDENCE_DUPLICATE')
        result[key] = value
    return result


def _invalid_constant(_value):
    raise ValueError('DEPENDENCY_EVIDENCE_CONSTANT')


def _read(raw, limit):
    if type(raw) is not bytes or not 1 <= len(raw) <= limit:
        raise ValueError('DEPENDENCY_EVIDENCE_SIZE')
    try:
        return json.loads(raw.decode('utf-8'), object_pairs_hook=_pairs,
                          parse_constant=_invalid_constant)
    except (ValueError, RecursionError):
        raise ValueError('DEPENDENCY_EVIDENCE_JSON') from None


def inspect_dependency_evidence(raw, *, expected_sha256, runtime_sha256,
                                model_manifest_sha256, revision, windows_build,
                                records, approved=None, halt_check=None):
    """Require one exact scoped evidence record per external policy reference.

    Records are supplied as an owner-controlled dict of name to JSON bytes.
    Declared Windows build and resolved library hash are not live observations.
    No disk, network, OS loader, model, or process access. Policy import graph
    must still be checked separately against a fresh runtime inspection.
    """
    def check():
        try:
            allowed = approved is True and halt_check() is False
        except Exception:
            allowed = False
        if not allowed:
            raise PermissionError('DEPENDENCY_EVIDENCE_NOT_AUTHORIZED')

    check()
    if (type(raw) is not bytes or not 1 <= len(raw) <= MAX_POLICY_BYTES or
            any(not _match(_HASH, value) for value in
                (expected_sha256, runtime_sha256, model_manifest_sha256)) or
            sha256(raw).hexdigest() != expected_sha256 or not _match(_REV, revision) or
            not _match(_BUILD, windows_build)):
        raise ValueError('DEPENDENCY_EVIDENCE_SCOPE')
    scope = (runtime_sha256, model_manifest_sha256, revision, 'windows-x64')
    policy = _read(raw, MAX_POLICY_BYTES)
    if (type(policy) is not dict or set(policy) != {'schema', 'runtime_sha256',
            'model_manifest_sha256', 'revision', 'platform', 'imports', 'external'} or
            type(policy['schema']) is not int or policy['schema'] != 1 or
            tuple(policy[key] for key in ('runtime_sha256', 'model_manifest_sha256',
                'revision', 'platform')) != scope or type(policy['imports']) is not list or
            type(policy['external']) is not list or len(policy['external']) > MAX_RECORDS or
            type(records) is not dict or len(records) != len(policy['external'])):
        raise ValueError('DEPENDENCY_EVIDENCE_POLICY')
    records = records.copy()
    previous = ''
    total = 0
    for row in policy['external']:
        check()
        if (type(row) is not dict or set(row) != {'name', 'evidence_sha256'} or
                not _dll(row['name']) or row['name'] <= previous or
                not _match(_HASH, row['evidence_sha256'])):
            raise ValueError('DEPENDENCY_EVIDENCE_REFERENCE')
        name = row['name']
        previous = name
        value = records.get(name)
        if type(value) is not bytes or not 1 <= len(value) <= MAX_RECORD_BYTES:
            raise ValueError('DEPENDENCY_EVIDENCE_RECORD_SIZE')
        total += len(value)
        if total > MAX_TOTAL_BYTES or sha256(value).hexdigest() != row['evidence_sha256']:
            raise ValueError('DEPENDENCY_EVIDENCE_HASH_OR_BUDGET')
        data = _read(value, MAX_RECORD_BYTES)
        if (type(data) is not dict or set(data) != {'schema', 'name', 'runtime_sha256',
                'model_manifest_sha256', 'revision', 'platform', 'windows_build',
                'resolved_name', 'resolved_sha256'} or type(data['schema']) is not int or
                data['schema'] != 1 or data['name'] != name or
                tuple(data[key] for key in ('runtime_sha256', 'model_manifest_sha256',
                    'revision', 'platform')) != scope or data['windows_build'] != windows_build or
                not _dll(data['resolved_name']) or not _match(_HASH, data['resolved_sha256'])):
            raise ValueError('DEPENDENCY_EVIDENCE_RECORD_SCOPE')
    check()
    return DependencyEvidenceInspection(expected_sha256, runtime_sha256,
        model_manifest_sha256, revision, windows_build, len(records), total)
