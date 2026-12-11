"""Read-only Windows version consistency observation; never OS attestation.

No loader inspection, process launch, registry writes or external authority.
A local privileged attacker can falsify observations; compatibility version
or serviced system files can disagree with the registry, which fails closed.
"""
from dataclasses import dataclass, field
import re
import sys

_KEY = r'SOFTWARE\Microsoft\Windows NT\CurrentVersion'
_NUMBER = r'(?:0|[1-9][0-9]{0,5})'
_BUILD = re.compile(r'10\.0\.[1-9][0-9]{0,5}\.' + _NUMBER)


@dataclass(frozen=True, slots=True)
class WindowsBuildObservation:
    windows_build: str
    os_attested: bool = field(default=False, init=False)
    loader_verified: bool = field(default=False, init=False)
    execution_authority: bool = field(default=False, init=False)
    external_authority: bool = field(default=False, init=False)


def _observe():
    if sys.platform != 'win32':
        raise ValueError('WINDOWS_BUILD_UNSUPPORTED')
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _KEY, 0,
                            winreg.KEY_QUERY_VALUE | winreg.KEY_WOW64_64KEY) as key:
            build, build_type = winreg.QueryValueEx(key, 'CurrentBuildNumber')
            ubr, ubr_type = winreg.QueryValueEx(key, 'UBR')
        version = sys.getwindowsversion().platform_version
    except (OSError, ImportError, AttributeError):
        raise ValueError('WINDOWS_BUILD_UNAVAILABLE') from None
    if (build_type != winreg.REG_SZ or type(build) is not str or
            not re.fullmatch(r'[1-9][0-9]{0,5}', build) or
            ubr_type != winreg.REG_DWORD or type(ubr) is not int or
            not 0 <= ubr <= 999999 or version != (10, 0, int(build))):
        raise ValueError('WINDOWS_BUILD_INVALID')
    return f'10.0.{build}.{ubr}'


def inspect_windows_build(expected, *, approved=None, halt_check=None):
    """Require two stable observations matching a declared Windows NT build.

    The 64-bit HKLM view is queried for only build and update revision. Python's
    platform_version provides a consistency check, not trustworthy feature
    detection. No system identity, architecture or security state is inferred.
    Registry operations are synchronous and cannot be forcibly interrupted.
    """
    def check():
        try:
            allowed = approved is True and halt_check() is False
        except Exception:
            allowed = False
        if not allowed:
            raise PermissionError('WINDOWS_BUILD_NOT_AUTHORIZED')

    check()
    if type(expected) is not str or not _BUILD.fullmatch(expected):
        raise ValueError('WINDOWS_BUILD_EXPECTED')
    first = _observe()
    check()
    second = _observe()
    check()
    if first != expected or second != expected:
        raise ValueError('WINDOWS_BUILD_MISMATCH')
    return WindowsBuildObservation(first)
