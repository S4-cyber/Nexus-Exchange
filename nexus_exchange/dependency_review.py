"""Compare trusted static import observations with an independently pinned review.

This contract neither authenticates observations nor resolves the Windows loader.
Evidence hashes refer to separately reviewed records; their contents are not read.
Only owner-side code may supply pins and observations, never a model or agent.
"""
from dataclasses import dataclass, field
from hashlib import sha256
import json
import re

MAX_POLICY_BYTES = 65536
MAX_BINARIES = 62
MAX_IMPORTS = 127
MAX_EDGES = 512
_HASH = re.compile(r'[0-9a-f]{64}')
_REV = re.compile(r'[0-9a-f]{40}')
_DLL = re.compile(r'[a-z0-9][a-z0-9_.-]{0,122}\.dll')
_BINARY = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}\.dll')
_DEVICE = re.compile(r'(?:con|prn|aux|nul|com[0-9]|lpt[0-9])', re.I)


@dataclass(frozen=True, slots=True)
class DependencyReview:
    policy_sha256: str
    runtime_sha256: str
    model_manifest_sha256: str
    binary_count: int
    external_count: int
    loader_verified: bool = field(default=False, init=False)
    execution_authority: bool = field(default=False, init=False)
    external_authority: bool = field(default=False, init=False)


def _guard(approved, halt_check):
    try:
        allowed = approved is True and halt_check() is False
    except Exception:
        allowed = False
    if not allowed:
        raise PermissionError('DEPENDENCY_REVIEW_NOT_AUTHORIZED')


def _match(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def _dll(name):
    return _match(_DLL, name) and not _DEVICE.fullmatch(name.split('.')[0])


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('DEPENDENCY_DUPLICATE_FIELD')
        result[key] = value
    return result


def _graph(rows):
    if type(rows) is not tuple or not 1 <= len(rows) <= MAX_BINARIES:
        raise ValueError('DEPENDENCY_GRAPH_SIZE')
    binaries = set()
    all_imports = set()
    edges = 0
    for row in rows:
        if type(row) is not tuple or len(row) != 2:
            raise ValueError('DEPENDENCY_GRAPH_ROW')
        binary, names = row
        if (type(binary) is not str or
                (binary != 'llama-cli.exe' and not _match(_BINARY, binary)) or
                _DEVICE.fullmatch(binary.split('.')[0]) or binary.lower() in binaries or
                type(names) is not tuple or len(names) > MAX_IMPORTS or
                any(not _dll(name) for name in names) or tuple(sorted(set(names))) != names):
            raise ValueError('DEPENDENCY_GRAPH_ROW')
        binaries.add(binary.lower())
        all_imports.update(names)
        edges += len(names)
        if edges > MAX_EDGES:
            raise ValueError('DEPENDENCY_GRAPH_EDGES')
    if 'llama-cli.exe' not in binaries or tuple(sorted(rows)) != rows:
        raise ValueError('DEPENDENCY_GRAPH_ORDER')
    return tuple(sorted(all_imports - (binaries - {'llama-cli.exe'})))


def review_dependencies(raw, *, expected_sha256, runtime_sha256, model_manifest_sha256,
                        revision, platform, static_imports, unbundled_imports,
                        approved=None, halt_check=None):
    """Compare exact normal-import graph and review references; never grant execution.

    Supply observations directly from a fresh trusted RuntimeInspection. A match
    only proves consistency with declared policy, not that the policy is safe.
    No implicit system DLL allowlist, filesystem reads, model or process launch.
    """
    _guard(approved, halt_check)
    if (type(raw) is not bytes or not 1 <= len(raw) <= MAX_POLICY_BYTES or
            any(not _match(_HASH, pin) for pin in (expected_sha256, runtime_sha256, model_manifest_sha256)) or
            sha256(raw).hexdigest() != expected_sha256 or not _match(_REV, revision) or
            platform != 'windows-x64'):
        raise ValueError('DEPENDENCY_POLICY_SCOPE')
    external = _graph(static_imports)
    if type(unbundled_imports) is not tuple or external != unbundled_imports:
        raise ValueError('DEPENDENCY_OBSERVATION_MISMATCH')
    try:
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=_pairs)
    except (ValueError, RecursionError):
        raise ValueError('DEPENDENCY_POLICY_JSON') from None
    if (type(data) is not dict or set(data) != {'schema', 'runtime_sha256',
            'model_manifest_sha256', 'revision', 'platform', 'imports', 'external'} or
            type(data['schema']) is not int or data['schema'] != 1 or
            (data['runtime_sha256'], data['model_manifest_sha256'], data['revision'], data['platform']) !=
            (runtime_sha256, model_manifest_sha256, revision, platform) or
            type(data['imports']) is not list or len(data['imports']) != len(static_imports) or
            type(data['external']) is not list or len(data['external']) != len(external)):
        raise ValueError('DEPENDENCY_POLICY_SCOPE')
    for row, (binary, names) in zip(data['imports'], static_imports):
        if (type(row) is not dict or set(row) != {'binary', 'dlls'} or
                row['binary'] != binary or row['dlls'] != list(names)):
            raise ValueError('DEPENDENCY_POLICY_GRAPH_MISMATCH')
    for row, name in zip(data['external'], external):
        if (type(row) is not dict or set(row) != {'name', 'evidence_sha256'} or
                row['name'] != name or not _match(_HASH, row['evidence_sha256'])):
            raise ValueError('DEPENDENCY_POLICY_EXTERNAL_MISMATCH')
    _guard(approved, halt_check)
    return DependencyReview(expected_sha256, runtime_sha256, model_manifest_sha256,
                            len(static_imports), len(external))
