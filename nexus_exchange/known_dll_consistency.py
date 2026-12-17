"""Check registry declarations against a reviewed static dependency graph.

Diagnostic only. Use fresh owner-side graph and binding observations. Neither
registry classification nor matching names proves a loader path or file identity.
"""
from dataclasses import dataclass, field
import re

from .windows_known_dlls import MAX_NAMES, _valid, inspect_known_dlls

_HASH = re.compile(r'[0-9a-f]{64}')


@dataclass(frozen=True, slots=True)
class KnownDllConsistency:
    direct_known: tuple[str, ...]
    unresolved: tuple[str, ...]
    loader_verified: bool = field(default=False, init=False)
    execution_authority: bool = field(default=False, init=False)
    external_authority: bool = field(default=False, init=False)


def inspect_known_dll_consistency(static_imports, bindings, *, approved=None,
                                  halt_check=None):
    """Reject known-name bundle collisions and inconsistent external bindings.

    All non-direct-known imports remain unresolved, including API-set aliases.
    No file reads, DLL loading, architecture attestation or execution. Caller
    must separately verify the graph and pinned evidence against measured bytes.
    """
    def check():
        try:
            allowed = approved is True and halt_check() is False
        except Exception:
            allowed = False
        if not allowed:
            raise PermissionError('KNOWN_DLL_CONSISTENCY_NOT_AUTHORIZED')

    check()
    if type(static_imports) is not tuple or not 1 <= len(static_imports) <= 62:
        raise ValueError('KNOWN_DLL_CONSISTENCY_GRAPH')
    binaries, imports = set(), set()
    edges = 0
    for row in static_imports:
        check()
        if type(row) is not tuple or len(row) != 2:
            raise ValueError('KNOWN_DLL_CONSISTENCY_GRAPH')
        binary, names = row
        if (type(binary) is not str or not binary.isascii() or
                (binary != 'llama-cli.exe' and not _valid(binary.lower())) or
                binary.lower() in binaries or type(names) is not tuple or
                len(names) > 127 or any(not _valid(n) for n in names) or
                tuple(sorted(set(names))) != names):
            raise ValueError('KNOWN_DLL_CONSISTENCY_GRAPH')
        binaries.add(binary.lower())
        imports.update(names)
        edges += len(names)
        if edges > MAX_NAMES:
            raise ValueError('KNOWN_DLL_CONSISTENCY_GRAPH')
    if 'llama-cli.exe' not in binaries or tuple(sorted(static_imports)) != static_imports:
        raise ValueError('KNOWN_DLL_CONSISTENCY_GRAPH')
    bundled = binaries - {'llama-cli.exe'}
    external = tuple(sorted(imports - bundled))
    if type(bindings) is not tuple or len(bindings) != len(external):
        raise ValueError('KNOWN_DLL_CONSISTENCY_BINDING_SCOPE')
    resolved = {}
    pins = {}
    for name, row in zip(external, bindings):
        check()
        if type(row) is not tuple or len(row) != 3:
            raise ValueError('KNOWN_DLL_CONSISTENCY_BINDING_SCOPE')
        source, target, pin = row
        if (type(source) is not str or source != name or not _valid(target) or
                target in bundled or type(pin) is not str or not _HASH.fullmatch(pin) or
                (target in pins and pins[target] != pin)):
            raise ValueError('KNOWN_DLL_CONSISTENCY_BINDING_SCOPE')
        resolved[name] = target
        pins[target] = pin
    query = tuple(sorted(imports | bundled | set(pins)))
    check()
    observation = inspect_known_dlls(query, approved=True, halt_check=halt_check)
    check()
    known = set(observation.declared_known)
    if known & bundled:
        raise ValueError('KNOWN_DLL_CONSISTENCY_BUNDLED_COLLISION')
    direct = tuple(name for name in external if name in known)
    if any(resolved[name] != name for name in direct):
        raise ValueError('KNOWN_DLL_CONSISTENCY_KNOWN_REDIRECT')
    check()
    return KnownDllConsistency(direct, tuple(name for name in external if name not in known))
