"""Read-only inspection of explicitly pinned, local weight bytes.

Trusted owner code supplies the directory, manifest pin, consent and budgets.
This is a preflight receipt, not model validation, sandboxing or launch authority.
The directory and ancestors must be controlled by the owner; no TOCTOU guarantee
for a later load, hostile filesystem, blocking I/O or concurrent privileged code.
"""
from dataclasses import dataclass, field
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
from time import monotonic

MAX_MANIFEST = 32768
MAX_FILES = 32
MAX_BYTES = 256 * 1024**3
MAX_SECONDS = 1800
CHUNK_BYTES = 1024**2
_HASH = re.compile(r'[0-9a-f]{64}')
_REV = re.compile(r'[0-9a-f]{40}')
_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}\.(?:gguf|safetensors)')
_DEVICE = re.compile(r'(?:con|prn|aux|nul|com[0-9]|lpt[0-9])', re.I)
_FORMATS = {('reasoning', 'llama_cpp'): 'gguf', ('vision', 'llama_cpp'): 'gguf',
            ('image', 'diffusers'): 'safetensors', ('video', 'diffusers'): 'safetensors'}


@dataclass(frozen=True, slots=True)
class PackInspection:
    manifest_sha256: str
    capability: str
    backend: str
    revision: str
    file_count: int
    total_bytes: int
    model_validated: bool = field(default=False, init=False)
    execution_authority: bool = field(default=False, init=False)
    external_authority: bool = field(default=False, init=False)


def _pairs(items):
    value = {}
    for key, item in items:
        if key in value:
            raise ValueError('MODEL_PACK_DUPLICATE_FIELD')
        value[key] = item
    return value


def _constant(_value):
    raise ValueError('MODEL_PACK_INVALID_VALUE')


def _manifest(raw, expected, budget):
    if (type(raw) is not bytes or not 1 <= len(raw) <= MAX_MANIFEST or
            type(expected) is not str or not _HASH.fullmatch(expected) or sha256(raw).hexdigest() != expected):
        raise ValueError('MODEL_PACK_MANIFEST_PIN')
    try:
        m = json.loads(raw.decode('utf-8'), object_pairs_hook=_pairs, parse_constant=_constant)
    except (ValueError, RecursionError):
        raise ValueError('MODEL_PACK_INVALID_MANIFEST') from None
    if (type(m) is not dict or set(m) != {'schema', 'capability', 'backend', 'revision', 'files'} or
            type(m['schema']) is not int or m['schema'] != 1 or
            type(m['capability']) is not str or type(m['backend']) is not str or
            (m['capability'], m['backend']) not in _FORMATS or
            type(m['revision']) is not str or not _REV.fullmatch(m['revision']) or
            type(m['files']) is not list or not 1 <= len(m['files']) <= MAX_FILES):
        raise ValueError('MODEL_PACK_INVALID_MANIFEST')
    suffix = '.' + _FORMATS[m['capability'], m['backend']]
    names = set()
    total = 0
    for item in m['files']:
        if (type(item) is not dict or set(item) != {'name', 'size', 'sha256'} or
                type(item['name']) is not str or not _NAME.fullmatch(item['name']) or
                not item['name'].endswith(suffix) or _DEVICE.fullmatch(item['name'].split('.')[0]) or
                item['name'].lower() in names or type(item['size']) is not int or
                not 8 <= item['size'] <= MAX_BYTES or type(item['sha256']) is not str or
                not _HASH.fullmatch(item['sha256'])):
            raise ValueError('MODEL_PACK_INVALID_FILE')
        names.add(item['name'].lower())
        total += item['size']
        if total > budget:
            raise ValueError('MODEL_PACK_BYTE_BUDGET')
    return m, total


def _plain(info, *, directory=False):
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if (not kind(info.st_mode) or getattr(info, 'st_file_attributes', 0) &
            getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)):
        raise ValueError('MODEL_PACK_UNSAFE_PATH')
    return info


def _stamp(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _same_file(a, b):
    # Path and handle timestamps may differ on Windows. Compare timestamps
    # only within the same view; compare size and IDs across views.
    return a.st_size == b.st_size and (not a.st_ino or not b.st_ino or
            (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino))


def _header(data, name, size):
    # Only a cheap format sanity check, never parse or deserialize tensors.
    if name.endswith('.gguf'):
        if len(data) < 8 or data[:4] != b'GGUF' or data[4:8] != b'\x03\x00\x00\x00':
            raise ValueError('MODEL_PACK_FORMAT')
    else:
        if len(data) < 9 or not 2 <= int.from_bytes(data[:8], 'little') <= min(size-8, 100_000_000) or data[8:9] != b'{':
            raise ValueError('MODEL_PACK_FORMAT')


def _inspect_file(path, item, check):
    check()
    before = _plain(path.lstat())
    if before.st_size != item['size']:
        raise ValueError('MODEL_PACK_SIZE')
    flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    fd = os.open(path, flags)
    try:
        opened = _plain(os.fstat(fd))
        if not _same_file(before, opened):
            raise ValueError('MODEL_PACK_FILE_CHANGED')
        remaining = item['size']
        hasher = sha256()
        first = True
        while remaining:
            check()
            data = os.read(fd, min(remaining, CHUNK_BYTES))
            check()
            if not data or len(data) > remaining:
                raise ValueError('MODEL_PACK_SIZE')
            if first:
                _header(data, item['name'], item['size'])
                first = False
            hasher.update(data)
            remaining -= len(data)
        if (_stamp(_plain(os.fstat(fd))) != _stamp(opened) or
                _stamp(_plain(path.lstat())) != _stamp(before) or hasher.hexdigest() != item['sha256']):
            raise ValueError('MODEL_PACK_FILE_CHANGED_OR_HASH')
    finally:
        os.close(fd)
    check()
    return _stamp(before)


def inspect_pack(directory, raw_manifest, *, expected_sha256, approved=None,
                 halt_check=None, byte_budget, timeout_seconds):
    """Verify bounded listed weight bytes, not a complete runnable model pack.

    Extra directory entries are never inspected or approved. A future worker must
    consume exact reviewed artifacts only, and repeat admission at load time.
    Two streaming passes read at most twice the admitted weight bytes; the
    byte budget bounds unique listed bytes, and one deadline covers both passes.
    Deadline is cooperative between I/O calls, not a hard process deadline.
    Rechecking bytes does not create an atomic snapshot or authorize later use.
    """
    if (type(byte_budget) is not int or not 1 <= byte_budget <= MAX_BYTES or
            type(timeout_seconds) is not int or not 1 <= timeout_seconds <= MAX_SECONDS):
        raise ValueError('MODEL_PACK_INVALID_BUDGET')
    deadline = monotonic() + timeout_seconds

    def check():
        try:
            allowed = approved is True and halt_check() is False
        except Exception:
            allowed = False
        if not allowed:
            raise PermissionError('MODEL_PACK_NOT_AUTHORIZED')
        if monotonic() >= deadline:
            raise TimeoutError('MODEL_PACK_TIMEOUT')

    check()
    m, total = _manifest(raw_manifest, expected_sha256, byte_budget)
    root = Path(directory)
    check()
    root_before = _stamp(_plain(root.lstat(), directory=True))
    inspected = []
    for item in m['files']:
        path = root / item['name']
        inspected.append((path, item, _inspect_file(path, item, check)))
    # File timestamps can be coarse or stale (including on Windows). A second
    # digest pass, in reverse order, rechecks earlier weights after later reads.
    # This is still best-effort inspection, not an immutable load-time snapshot.
    for path, item, stamp in reversed(inspected):
        check()
        if _inspect_file(path, item, check) != stamp:
            raise ValueError('MODEL_PACK_FILE_CHANGED')
    for path, _, stamp in inspected:
        check()
        if _stamp(_plain(path.lstat())) != stamp:
            raise ValueError('MODEL_PACK_FILE_CHANGED')
    if _stamp(_plain(root.lstat(), directory=True)) != root_before:
        raise ValueError('MODEL_PACK_DIRECTORY_CHANGED')
    check()
    return PackInspection(expected_sha256, m['capability'], m['backend'], m['revision'], len(m['files']), total)
