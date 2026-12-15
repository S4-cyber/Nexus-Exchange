"""Read-only KnownDLLs registry observation, not effective loader resolution.

Only the 64-bit registry view is inspected. No DLL is loaded or trusted and
no path, registry contents beyond requested names, or authority is returned.
"""
from dataclasses import dataclass, field
import re
import sys

MAX_NAMES = 512
_DLL = re.compile(r'[a-z0-9][a-z0-9_.-]{0,122}\.dll')
_DEVICE = re.compile(r'(?:con|prn|aux|nul|com[0-9]|lpt[0-9])', re.I)
_KEY = r'SYSTEM\CurrentControlSet\Control\Session Manager\KnownDLLs'


@dataclass(frozen=True, slots=True)
class KnownDllObservation:
    declared_known: tuple[str, ...]
    not_observed: tuple[str, ...]
    loader_verified: bool = field(default=False, init=False)
    execution_authority: bool = field(default=False, init=False)
    external_authority: bool = field(default=False, init=False)


def _valid(name):
    return (type(name) is str and _DLL.fullmatch(name) is not None and
            _DEVICE.fullmatch(name.split('.')[0]) is None)


def _normalize_rows(rows, reg_sz):
    if not 1 <= len(rows) <= MAX_NAMES:
        raise ValueError('KNOWN_DLLS_REGISTRY_COUNT')
    names = set()
    for label, value, kind in rows:
        if type(label) is not str or len(label) > 256:
            raise ValueError('KNOWN_DLLS_REGISTRY_VALUE')
        # Directory metadata is not a DLL declaration and is never returned.
        if label.lower() in ('dlldirectory', 'dlldirectory32'):
            continue
        if type(value) is not str or not value.isascii() or len(value) > 127 or kind != reg_sz:
            raise ValueError('KNOWN_DLLS_REGISTRY_VALUE')
        name = value.lower()
        if not _valid(name) or name in names:
            raise ValueError('KNOWN_DLLS_REGISTRY_VALUE')
        names.add(name)
    if not names:
        raise ValueError('KNOWN_DLLS_REGISTRY_EMPTY')
    return tuple(sorted(names))


def _read_names(check):
    if sys.platform != 'win32':
        raise OSError('Windows required')
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _KEY, 0,
                        winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
        before = winreg.QueryInfoKey(key)
        count = before[1]
        if not 1 <= count <= MAX_NAMES:
            raise ValueError('KNOWN_DLLS_REGISTRY_COUNT')
        rows = []
        for index in range(count):
            check()
            rows.append(winreg.EnumValue(key, index))
        if winreg.QueryInfoKey(key) != before:
            raise ValueError('KNOWN_DLLS_REGISTRY_CHANGED')
    return _normalize_rows(rows, winreg.REG_SZ)


def inspect_known_dlls(names, *, approved=None, halt_check=None):
    """Classify exact sorted lower-case imports using two registry snapshots.

    This is a diagnostic only: API-set mapping, redirection, loaded modules,
    actual KnownDLL object namespace, process architecture and file bytes are
    not verified. No execution or registry writes; no retry on disagreement.
    """
    def check():
        try:
            allowed = approved is True and halt_check() is False
        except Exception:
            allowed = False
        if not allowed:
            raise PermissionError('KNOWN_DLLS_NOT_AUTHORIZED')

    check()
    if (type(names) is not tuple or len(names) > MAX_NAMES or
            any(not _valid(name) for name in names) or
            tuple(sorted(set(names))) != names):
        raise ValueError('KNOWN_DLLS_INVALID_IMPORTS')
    try:
        first = _read_names(check)
        check()
        second = _read_names(check)
    except PermissionError:
        raise PermissionError('KNOWN_DLLS_NOT_AUTHORIZED_OR_ACCESS_DENIED') from None
    except (OSError, ValueError):
        raise ValueError('KNOWN_DLLS_UNAVAILABLE') from None
    check()
    if first != second:
        raise ValueError('KNOWN_DLLS_REGISTRY_CHANGED')
    known = set(first)
    return KnownDllObservation(tuple(name for name in names if name in known),
                               tuple(name for name in names if name not in known))
