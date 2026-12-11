"""Measure pinned directly declared KnownDLL files under registry SystemRoot.

Read-only diagnostic, not effective loader resolution or OS attestation. A
trusted local Windows host and trusted ancestors are required; a privileged
attacker, filesystem redirection or later load may defeat these observations.
"""
from dataclasses import dataclass, field
from hashlib import sha256
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import sys
from time import monotonic

from .known_dll_consistency import KnownDllConsistency, inspect_known_dll_consistency
from .dependency_files import MAX_BYTES

_ROOT = re.compile(r'[A-Za-z]:\\[A-Za-z0-9_-]+(?:\\[A-Za-z0-9_-]+){0,7}')
_DEVICE = re.compile(r'(?:con|prn|aux|nul|com[0-9]|lpt[0-9])', re.I)
_KEY = r'SOFTWARE\Microsoft\Windows NT\CurrentVersion'


@dataclass(frozen=True, slots=True)
class System32Measurement:
    files: tuple[tuple[str, str], ...]
    unresolved: tuple[str, ...]
    multilink_names: tuple[str, ...]
    total_bytes: int
    loader_verified: bool = field(default=False, init=False)
    os_attested: bool = field(default=False, init=False)
    execution_authority: bool = field(default=False, init=False)
    external_authority: bool = field(default=False, init=False)


def _parse_system_root(value):
    if (type(value) is not str or len(value) > 200 or not _ROOT.fullmatch(value) or
            any(_DEVICE.fullmatch(part) for part in value[3:].split('\\'))):
        raise ValueError('SYSTEM32_ROOT_INVALID')
    return PureWindowsPath(value) / 'System32'


def _system_directory():
    # A 64-bit interpreter avoids normal 32-bit System32 redirection. This
    # does not attest native CPU architecture, drive type or loader behavior.
    if sys.platform != 'win32' or sys.maxsize <= 2**32:
        raise ValueError('SYSTEM32_UNSUPPORTED')
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _KEY, 0,
                            winreg.KEY_QUERY_VALUE | winreg.KEY_WOW64_64KEY) as key:
            value, kind = winreg.QueryValueEx(key, 'SystemRoot')
        if kind != winreg.REG_SZ:
            raise ValueError('SYSTEM32_ROOT_INVALID')
    except (OSError, ImportError):
        raise ValueError('SYSTEM32_ROOT_UNAVAILABLE') from None
    return Path(_parse_system_root(value))


def _identity(info, directory=False):
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    # Windows stat_result may expose the attribute field as None rather
    # than omit it. Unknown Windows metadata is not proof of a plain file.
    attributes = getattr(info, 'st_file_attributes', None if sys.platform == 'win32' else 0)
    if (not kind(info.st_mode) or type(attributes) is not int or attributes < 0 or
            attributes & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400) or
            not info.st_ino or (not directory and info.st_nlink < 1)):
        raise ValueError('SYSTEM32_UNSAFE_OR_UNAVAILABLE_IDENTITY')
    return info.st_dev, info.st_ino


def _stamp(info):
    return (*_identity(info), info.st_size, info.st_mtime_ns,
            info.st_ctime_ns, info.st_nlink)


def _measure(path, pin, budget, check):
    check()
    before = _stamp(path.lstat())
    size = before[2]
    if not 1 <= size <= budget:
        raise ValueError('SYSTEM32_FILE_BUDGET')
    flags = (os.O_RDONLY | getattr(os, 'O_BINARY', 0) |
             getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
    fd = os.open(path, flags)
    try:
        opened = _stamp(os.fstat(fd))
        # Windows path and handle views can disagree on timestamp precision
        # or semantics. Require the same nonzero file identity, size and link
        # count across views; compare full timestamps within each view.
        if (opened[:3] != before[:3] or opened[-1] != before[-1] or
                (sys.platform != 'win32' and opened != before)):
            raise ValueError('SYSTEM32_FILE_CHANGED')
        digest = sha256()
        remaining = size
        while remaining:
            check()
            block = os.read(fd, min(remaining, 1024**2))
            check()
            if not block:
                raise ValueError('SYSTEM32_FILE_CHANGED')
            digest.update(block)
            remaining -= len(block)
        if (digest.hexdigest() != pin or _stamp(os.fstat(fd)) != opened or
                _stamp(path.lstat()) != before):
            raise ValueError('SYSTEM32_HASH_OR_CHANGE')
    finally:
        os.close(fd)
    return before, opened


def inspect_system32(static_imports, bindings, *, byte_budget, timeout_seconds,
                     approved=None, halt_check=None):
    """Measure exact pins only for direct KnownDLL declarations, twice.

    Caller must supply independently validated static graph and evidence pins.
    Multiple hardlinks are allowed only in this scope, with stable identity,
    link count and bytes. The generic bundle file inspector remains unchanged.
    No caller-selected root, no unknown-name reads and no actual DLL loading.
    Unresolved imports remain unresolved. Cooperative deadline, not an atomic
    snapshot, immutable file handle lease, or containment boundary.
    """
    if (type(byte_budget) is not int or not 1 <= byte_budget <= MAX_BYTES or
            type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 1800):
        raise ValueError('SYSTEM32_INVALID_BUDGET')
    deadline = monotonic() + timeout_seconds

    def check():
        try:
            allowed = approved is True and halt_check() is False
        except Exception:
            allowed = False
        if not allowed:
            raise PermissionError('SYSTEM32_NOT_AUTHORIZED')
        if monotonic() >= deadline:
            raise TimeoutError('SYSTEM32_TIMEOUT')

    def child_halt():
        check()
        return False

    def classify():
        check()
        result = inspect_known_dll_consistency(static_imports, bindings,
            approved=True, halt_check=child_halt)
        check()
        return result

    check()
    observation = classify()
    if not observation.direct_known:
        raise ValueError('SYSTEM32_NO_DIRECT_KNOWN')
    pins = {name: pin for name, target, pin in bindings
            if name in observation.direct_known and target == name}
    if tuple(sorted(pins)) != observation.direct_known:
        raise ValueError('SYSTEM32_PIN_SCOPE')
    try:
        root = _system_directory()
        check()
        root_id = _identity(root.lstat(), directory=True)
        total = 0
        measured = []
        for name, pin in sorted(pins.items()):
            stamp = _measure(root / name, pin, byte_budget - total, check)
            total += stamp[0][2]
            measured.append((name, pin, stamp))
        for name, pin, stamp in reversed(measured):
            if _measure(root / name, pin, stamp[0][2], check) != stamp:
                raise ValueError('SYSTEM32_FILE_CHANGED')
        if classify() != observation or _system_directory() != root:
            raise ValueError('SYSTEM32_OBSERVATION_CHANGED')
        for name, _, stamp in measured:
            check()
            if _stamp((root / name).lstat()) != stamp[0]:
                raise ValueError('SYSTEM32_FILE_CHANGED')
        if _identity(root.lstat(), directory=True) != root_id:
            raise ValueError('SYSTEM32_ROOT_CHANGED')
    except PermissionError:
        raise PermissionError('SYSTEM32_NOT_AUTHORIZED_OR_ACCESS_DENIED') from None
    except TimeoutError:
        raise
    except OSError:
        raise ValueError('SYSTEM32_FILE_UNAVAILABLE') from None
    check()
    return System32Measurement(tuple(sorted(pins.items())), observation.unresolved,
        tuple(name for name, _, stamp in measured if stamp[0][-1] > 1), total)
