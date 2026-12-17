"""Read-only, owner-pinned Windows llama.cpp bundle inspection.

Not binary validation, dependency resolution, publisher authentication, isolation
or launch authorization. Owner-controlled local directory and ancestors required.
No subprocesses, model loading or network operations.
"""
from dataclasses import dataclass, field
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
from time import monotonic

from .pe_preflight import PREFIX_LIMIT
from .pe_imports import inspect_imports
from .runtime_build_lock import MAX_LOCK_BYTES, check_build_lock

MAX_BYTES = 8 * 1024**3
MAX_FILES = 64
MAX_MANIFEST = 32768
_HASH = re.compile(r'[0-9a-f]{64}')
_REV = re.compile(r'[0-9a-f]{40}')
_DLL = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}\.dll')
_DEVICE = re.compile(r'(?:con|prn|aux|nul|com[0-9]|lpt[0-9])', re.I)
_REQUIRED = {'llama-cli.exe', 'LICENSE.txt', 'build-lock.json'}


@dataclass(frozen=True, slots=True)
class RuntimeInspection:
    runtime_sha256: str
    model_manifest_sha256: str
    revision: str
    platform: str
    file_count: int
    total_bytes: int
    static_imports: tuple[tuple[str, tuple[str, ...]], ...] = ()
    unbundled_imports: tuple[str, ...] = ()
    runtime_validated: bool = field(default=False, init=False)
    execution_authority: bool = field(default=False, init=False)
    external_authority: bool = field(default=False, init=False)


def _pin(value):
    return type(value) is str and _HASH.fullmatch(value) is not None


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError('RUNTIME_DUPLICATE_FIELD')
        result[key] = value
    return result


def _manifest(raw, expected, model_pin, budget):
    if (type(raw) is not bytes or not 1 <= len(raw) <= MAX_MANIFEST or
            not _pin(expected) or sha256(raw).hexdigest() != expected or not _pin(model_pin)):
        raise ValueError('RUNTIME_MANIFEST_PIN')
    try:
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=_pairs)
    except (ValueError, RecursionError):
        raise ValueError('RUNTIME_MANIFEST_INVALID') from None
    if (type(data) is not dict or set(data) != {'schema', 'backend', 'platform', 'revision',
            'model_manifest_sha256', 'files'} or type(data['schema']) is not int or
            data['schema'] != 1 or data['backend'] != 'llama_cpp' or
            data['platform'] != 'windows-x64' or data['model_manifest_sha256'] != model_pin or
            type(data['revision']) is not str or not _REV.fullmatch(data['revision']) or
            type(data['files']) is not list or not 3 <= len(data['files']) <= MAX_FILES):
        raise ValueError('RUNTIME_MANIFEST_INVALID')
    names = set()
    folded = set()
    total = 0
    for row in data['files']:
        if type(row) is not dict or set(row) != {'name', 'size', 'sha256'}:
            raise ValueError('RUNTIME_FILE_INVALID')
        name = row['name']
        if (type(name) is not str or (name not in _REQUIRED and not _DLL.fullmatch(name)) or
                _DEVICE.fullmatch(name.split('.')[0]) or name.lower() in folded or
                type(row['size']) is not int or not 1 <= row['size'] <= budget or
                not _pin(row['sha256'])):
            raise ValueError('RUNTIME_FILE_INVALID')
        if name == 'build-lock.json' and row['size'] > MAX_LOCK_BYTES:
            raise ValueError('BUILD_LOCK_SIZE')
        names.add(name)
        folded.add(name.lower())
        total += row['size']
        if total > budget:
            raise ValueError('RUNTIME_BYTE_BUDGET')
    if not _REQUIRED <= names:
        raise ValueError('RUNTIME_REQUIRED_FILES')
    return data, names, total


def _plain(info, directory=False):
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if (not kind(info.st_mode) or getattr(info, 'st_file_attributes', 0) &
            getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400) or
            (not directory and info.st_nlink != 1)):
        raise ValueError('RUNTIME_UNSAFE_PATH')
    return info


def _stamp(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_nlink)


def _inventory(root, names, check):
    observed = set()
    with os.scandir(root) as entries:
        for entry in entries:
            check()
            if entry.name not in names or entry.name in observed:
                raise ValueError('RUNTIME_UNLISTED_ENTRY')
            _plain((root / entry.name).lstat())
            observed.add(entry.name)
    if observed != names:
        raise ValueError('RUNTIME_MISSING_ENTRY')


def _read(root, row, check, *, build_context):
    check()
    path = root / row['name']
    before = _plain(path.lstat())
    if before.st_size != row['size']:
        raise ValueError('RUNTIME_SIZE')
    flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    fd = os.open(path, flags)
    try:
        opened = _plain(os.fstat(fd))
        if (opened.st_size != before.st_size or (opened.st_ino and before.st_ino and
                (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino))):
            raise ValueError('RUNTIME_FILE_CHANGED')
        remaining = row['size']
        digest = sha256()
        prefix = bytearray()
        native = row['name'].endswith(('.exe', '.dll'))
        is_lock = row['name'] == 'build-lock.json'
        if is_lock and remaining > MAX_LOCK_BYTES:
            raise ValueError('BUILD_LOCK_SIZE')
        while remaining:
            check()
            block = os.read(fd, min(remaining, 1024**2))
            check()
            if not block:
                raise ValueError('RUNTIME_SIZE')
            if native and len(prefix) < PREFIX_LIMIT:
                prefix.extend(block[:PREFIX_LIMIT-len(prefix)])
            if is_lock:
                prefix.extend(block)
            remaining -= len(block)
            digest.update(block)
        imports = ()
        if native:
            def read_at(offset, length):
                check()
                os.lseek(fd, offset, os.SEEK_SET)
                data = os.read(fd, length)
                check()
                return data

            imports = inspect_imports(bytes(prefix), row['size'],
                                      dll=row['name'].endswith('.dll'), read_at=read_at)
        if (digest.hexdigest() != row['sha256'] or _stamp(_plain(os.fstat(fd))) != _stamp(opened) or
                _stamp(_plain(path.lstat())) != _stamp(before)):
            raise ValueError('RUNTIME_HASH_OR_CHANGE')
        if is_lock:
            check_build_lock(bytes(prefix), **build_context)
    finally:
        os.close(fd)
    return _stamp(before), imports


def inspect_runtime(directory, raw_manifest, *, expected_sha256, model_manifest_sha256,
                    approved=None, halt_check=None, byte_budget, timeout_seconds):
    """Check a closed flat bundle against an independently reviewed manifest.

    Two full hash passes plus bounded normal-import reads. Deadline is cooperative
    between I/O calls. Not an immutable snapshot or complete OS loader inventory.
    The model pin is a declared binding, not proof of model inspection.
    """
    if (type(byte_budget) is not int or not 1 <= byte_budget <= MAX_BYTES or
            type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 1800):
        raise ValueError('RUNTIME_INVALID_BUDGET')
    deadline = monotonic() + timeout_seconds

    def check():
        try:
            allowed = approved is True and halt_check() is False
        except Exception:
            allowed = False
        if not allowed:
            raise PermissionError('RUNTIME_NOT_AUTHORIZED')
        if monotonic() >= deadline:
            raise TimeoutError('RUNTIME_TIMEOUT')

    check()
    data, names, total = _manifest(raw_manifest, expected_sha256, model_manifest_sha256, byte_budget)
    root = Path(directory)
    if not root.is_absolute() or str(root).startswith(('//', '\\\\')):
        raise ValueError('RUNTIME_LOCAL_DIRECTORY_REQUIRED')
    before = _stamp(_plain(root.lstat(), directory=True))
    _inventory(root, names, check)
    build_context = dict(revision=data['revision'],
                         files=[row for row in data['files'] if row['name'] != 'build-lock.json'])
    checked = [(row, _read(root, row, check, build_context=build_context)) for row in data['files']]
    for row, stamp in reversed(checked):
        if _read(root, row, check, build_context=build_context) != stamp:
            raise ValueError('RUNTIME_FILE_CHANGED')
    _inventory(root, names, check)
    for row, (stamp, _imports) in checked:
        check()
        if _stamp(_plain((root / row['name']).lstat())) != stamp:
            raise ValueError('RUNTIME_FILE_CHANGED')
    if _stamp(_plain(root.lstat(), directory=True)) != before:
        raise ValueError('RUNTIME_DIRECTORY_CHANGED')
    check()
    static_imports = tuple(sorted((row['name'], imports)
                                  for row, (_stamp_value, imports) in checked
                                  if row['name'].endswith(('.exe', '.dll'))))
    bundled = {name.lower() for name in names if name.endswith('.dll')}
    unbundled = tuple(sorted({name for _, imports in static_imports for name in imports}
                             - bundled))
    return RuntimeInspection(expected_sha256, model_manifest_sha256, data['revision'],
                             data['platform'], len(names), total, static_imports, unbundled)
