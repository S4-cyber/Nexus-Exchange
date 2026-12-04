"""Measure explicitly pinned local DLL file bytes without loading libraries.

Only owner-selected local ordinary directories with trusted ancestors are in
scope. This is not loader resolution, OS attestation or execution permission.
Extra directory entries are not inspected. A later load can see different bytes.
"""
from dataclasses import dataclass, field
from hashlib import sha256
import os
from pathlib import Path
import re
import stat
import sys
from time import monotonic

MAX_BYTES = 8 * 1024**3
MAX_FILES = 512
_HASH = re.compile(r'[0-9a-f]{64}')
_DLL = re.compile(r'[a-z0-9][a-z0-9_.-]{0,122}\.dll')
_DEVICE = re.compile(r'(?:con|prn|aux|nul|com[0-9]|lpt[0-9])', re.I)


@dataclass(frozen=True, slots=True)
class DependencyFileInspection:
    files: tuple[tuple[str, str], ...]
    file_count: int
    total_bytes: int
    loader_verified: bool = field(default=False, init=False)
    os_build_verified: bool = field(default=False, init=False)
    execution_authority: bool = field(default=False, init=False)
    external_authority: bool = field(default=False, init=False)


def _plain(info, *, directory=False):
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    # Missing Windows file attributes are not evidence of a plain path.
    attributes = getattr(info, 'st_file_attributes', None if sys.platform == 'win32' else 0)
    if (not kind(info.st_mode) or type(attributes) is not int or attributes < 0 or
            attributes &
            getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400) or
            (not directory and info.st_nlink != 1)):
        raise ValueError('DEPENDENCY_FILE_UNSAFE_PATH')
    return info


def _stamp(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
            info.st_ctime_ns, info.st_nlink)


def _read(path, expected, budget, check):
    check()
    before = _plain(path.lstat())
    if not 1 <= before.st_size <= budget:
        raise ValueError('DEPENDENCY_FILE_SIZE_OR_BUDGET')
    flags = (os.O_RDONLY | getattr(os, 'O_BINARY', 0) |
             getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
    fd = os.open(path, flags)
    try:
        opened = _plain(os.fstat(fd))
        # Windows lstat may omit identity information present in fstat.
        if (opened.st_size != before.st_size or (opened.st_ino and before.st_ino and
                (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino))):
            raise ValueError('DEPENDENCY_FILE_CHANGED')
        remaining = before.st_size
        digest = sha256()
        while remaining:
            check()
            block = os.read(fd, min(remaining, 1024**2))
            check()
            if not block:
                raise ValueError('DEPENDENCY_FILE_CHANGED')
            digest.update(block)
            remaining -= len(block)
        if (digest.hexdigest() != expected or _stamp(_plain(os.fstat(fd))) != _stamp(opened) or
                _stamp(_plain(path.lstat())) != _stamp(before)):
            raise ValueError('DEPENDENCY_FILE_HASH_OR_CHANGE')
    finally:
        os.close(fd)
    return _stamp(before), before.st_size


def inspect_dependency_files(directory, pins, *, byte_budget, timeout_seconds,
                             approved=None, halt_check=None):
    """Check exact owner-supplied lower-case names and hashes in two passes.

    Pins must be derived by trusted caller code from verified evidence; this
    function does not do that derivation or verify evidence provenance. Unique
    bytes bounded by byte_budget; actual reads may reach twice that amount.
    Deadline is cooperative and cannot interrupt blocking filesystem calls.
    No guarantee of atomic snapshot, case-sensitive Windows lookup, hostile
    ancestor replacement or subsequent load integrity. No library is loaded.
    """
    if (type(byte_budget) is not int or not 1 <= byte_budget <= MAX_BYTES or
            type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 1800):
        raise ValueError('DEPENDENCY_FILE_INVALID_BUDGET')
    deadline = monotonic() + timeout_seconds

    def check():
        try:
            allowed = approved is True and halt_check() is False
        except Exception:
            allowed = False
        if not allowed:
            raise PermissionError('DEPENDENCY_FILE_NOT_AUTHORIZED')
        if monotonic() >= deadline:
            raise TimeoutError('DEPENDENCY_FILE_TIMEOUT')

    check()
    if type(pins) is not dict or len(pins) > MAX_FILES:
        raise ValueError('DEPENDENCY_FILE_INVALID_PINS')
    pins = pins.copy()
    for name, pin in pins.items():
        if (type(name) is not str or not _DLL.fullmatch(name) or
                _DEVICE.fullmatch(name.split('.')[0]) or
                type(pin) is not str or not _HASH.fullmatch(pin)):
            raise ValueError('DEPENDENCY_FILE_INVALID_PIN')
    root = Path(directory)
    if not root.is_absolute() or str(root).startswith(('//', '\\\\')):
        raise ValueError('DEPENDENCY_FILE_LOCAL_DIRECTORY_REQUIRED')
    check()
    before = _stamp(_plain(root.lstat(), directory=True))
    checked = []
    total = 0
    for name, pin in sorted(pins.items()):
        stamp, size = _read(root / name, pin, byte_budget - total, check)
        checked.append((name, pin, stamp, size))
        total += size
    for name, pin, stamp, size in reversed(checked):
        if _read(root / name, pin, size, check) != (stamp, size):
            raise ValueError('DEPENDENCY_FILE_CHANGED')
    for name, _, stamp, _ in checked:
        check()
        if _stamp(_plain((root / name).lstat())) != stamp:
            raise ValueError('DEPENDENCY_FILE_CHANGED')
    if _stamp(_plain(root.lstat(), directory=True)) != before:
        raise ValueError('DEPENDENCY_FILE_DIRECTORY_CHANGED')
    check()
    return DependencyFileInspection(tuple(sorted(pins.items())), len(pins), total)
