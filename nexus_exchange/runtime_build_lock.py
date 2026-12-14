"""Strict declaration check for an owner-pinned llama.cpp build lock.

The parent runtime manifest must independently bind the exact lock bytes.
This checks consistency only, not authenticity, dependency completeness,
reproducibility, CPU-only behavior or permission to execute.
"""
import json
import re

MAX_LOCK_BYTES = 32768
_HASH = re.compile(r'[0-9a-f]{64}')
_REV = re.compile(r'[0-9a-f]{40}')
_COMPONENT = re.compile(r'[a-z0-9][a-z0-9_-]{0,63}')
_VERSION = re.compile(r'[0-9][0-9A-Za-z._+-]{0,63}')
_DLL = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}\.dll')
_FIELDS = {'schema', 'source', 'revision', 'platform', 'profile', 'recipe_sha256',
           'tools', 'dependencies', 'outputs'}


def _match(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError('BUILD_LOCK_DUPLICATE_FIELD')
        result[key] = value
    return result


def _components(rows, seen, limit):
    if type(rows) is not list or len(rows) > limit:
        raise ValueError('BUILD_LOCK_COMPONENT_COUNT')
    names = set()
    for row in rows:
        if (type(row) is not dict or set(row) != {'name', 'version', 'sha256'} or
                not _match(_COMPONENT, row['name']) or row['name'] in seen or
                not _match(_VERSION, row['version']) or not _match(_HASH, row['sha256'])):
            raise ValueError('BUILD_LOCK_COMPONENT')
        names.add(row['name'])
        seen.add(row['name'])
    return names


def _outputs(rows):
    if type(rows) is not list or not 2 <= len(rows) <= 63:
        raise ValueError('BUILD_LOCK_OUTPUT_COUNT')
    result = {}
    for row in rows:
        if type(row) is not dict or set(row) != {'name', 'size', 'sha256'}:
            raise ValueError('BUILD_LOCK_OUTPUT')
        name = row['name']
        if (type(name) is not str or
                (name not in ('llama-cli.exe', 'LICENSE.txt') and not _match(_DLL, name)) or
                name.lower() in result or type(row['size']) is not int or
                not 1 <= row['size'] <= 8 * 1024**3 or not _match(_HASH, row['sha256'])):
            raise ValueError('BUILD_LOCK_OUTPUT')
        result[name.lower()] = (name, row['size'], row['sha256'])
    if not {'llama-cli.exe', 'license.txt'} <= result.keys():
        raise ValueError('BUILD_LOCK_REQUIRED_OUTPUT')
    return result


def check_build_lock(raw, *, revision, files):
    """Check a CPU-profile declaration against non-lock runtime manifest rows."""
    if type(raw) is not bytes or not 1 <= len(raw) <= MAX_LOCK_BYTES:
        raise ValueError('BUILD_LOCK_SIZE')
    try:
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=_pairs)
    except (ValueError, RecursionError):
        raise ValueError('BUILD_LOCK_JSON') from None
    if (type(data) is not dict or set(data) != _FIELDS or type(data['schema']) is not int or
            data['schema'] != 1 or data['source'] != 'https://github.com/ggml-org/llama.cpp' or
            data['platform'] != 'windows-x64' or data['profile'] != 'cpu' or
            not _match(_REV, revision) or data['revision'] != revision or
            not _match(_HASH, data['recipe_sha256'])):
        raise ValueError('BUILD_LOCK_HEADER')
    seen = set()
    tools = _components(data['tools'], seen, 16)
    if 'cmake' not in tools or len(tools & {'msvc', 'clang-cl'}) != 1:
        raise ValueError('BUILD_LOCK_TOOLCHAIN')
    _components(data['dependencies'], seen, 64)
    if _outputs(data['outputs']) != _outputs(files):
        raise ValueError('BUILD_LOCK_OUTPUT_MISMATCH')
