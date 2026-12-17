"""Small, per-Windows-user protected records. No plaintext fallback."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path, PureWindowsPath
import tempfile
import stat
import struct
import sys
import re
from datetime import date

KINDS = ("bank", "docusign", "sam", "zoho")
_ZOHO_FIELDS = frozenset({"version", "region", "email", "client_id", "client_secret", "refresh_token"})
_ZOHO_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_ZOHO_CREDENTIAL = re.compile(r"[A-Za-z0-9._~-]{1,4096}")


def sam_renewal_status(record, today):
    """Owner-declared UTC calendar date, never proof of provider validity."""
    if type(today) is not date:
        raise ValueError("SAM renewal check requires a calendar date.")
    if record is None:
        return "missing", "Add a SAM.gov key in Accounts to enable this source."
    invalid = ("invalid", "SAM.gov protected record or renewal date is invalid; reconnect in Accounts.")
    if (type(record) is not dict or type(record.get("key")) is not str
            or re.fullmatch(r"[A-Za-z0-9_-]{8,256}", record["key"]) is None):
        return invalid
    if "renewed_on" not in record:
        return "unknown", "SAM.gov key saved; renewal date unknown. Check Accounts; access unverified."
    raw = record["renewed_on"]
    if type(raw) is not str or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw) is None:
        return invalid
    try:
        age = (today - date.fromisoformat(raw)).days
    except ValueError:
        return invalid
    if age < 0:
        return invalid
    if age >= 90:
        return "due", "SAM.gov renewal due by declared date; automatic search paused. Renew in Accounts."
    if age >= 75:
        days = 90 - age
        return "warning", f"SAM.gov renewal due in {days} {'day' if days == 1 else 'days'} by declared date; review Accounts."
    return "current", "SAM.gov key saved; declared renewal schedule current. Access unverified."


def _validate_zoho(value):
    """Local credential shape only, never evidence of OAuth scope or authority."""
    if (type(value) is not dict or set(value) != _ZOHO_FIELDS or
            type(value["version"]) is not int or value["version"] != 1 or
            type(value["region"]) is not str or value["region"] != "US" or
            type(value["email"]) is not str or len(value["email"]) > 254 or
            not _ZOHO_EMAIL.fullmatch(value["email"]) or
            any(type(value[key]) is not str or not _ZOHO_CREDENTIAL.fullmatch(value[key])
                for key in ("client_id", "client_secret", "refresh_token"))):
        raise ValueError("Invalid protected Zoho credential record.")
    return value


def _require_windows_fixed_drive(root):
    """Read-only Win32 drive classification; not volume identity or ACL proof."""
    denied = "OWNER_STORAGE_DRIVE_UNAVAILABLE"
    if os.name != "nt" or type(root) is not str or re.fullmatch(r"[A-Za-z]:\\", root) is None:
        raise PermissionError(denied)
    try:
        kernel = ctypes.WinDLL("kernel32.dll", winmode=0x800)
        query = kernel.GetDriveTypeW
        query.argtypes = [wintypes.LPCWSTR]
        query.restype = wintypes.UINT
        kind = query(root)
    except (OSError, AttributeError, TypeError, ValueError, ctypes.ArgumentError):
        raise PermissionError(denied) from None
    if type(kind) is not int or kind != 3:  # DRIVE_FIXED
        raise PermissionError(denied)
    _require_windows_acl_volume(root)


def _require_windows_acl_volume(root):
    """Require a writable ACL-capable volume; not proof of actual file ACLs."""
    denied = "OWNER_STORAGE_VOLUME_UNAVAILABLE"
    if os.name != "nt" or type(root) is not str or re.fullmatch(r"[A-Za-z]:\\", root) is None:
        raise PermissionError(denied)
    try:
        kernel = ctypes.WinDLL("kernel32.dll", winmode=0x800)
        query = kernel.GetVolumeInformationW
        query.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD,
                          wintypes.LPDWORD, wintypes.LPDWORD, wintypes.LPDWORD,
                          wintypes.LPWSTR, wintypes.DWORD]
        query.restype = wintypes.BOOL
        flags = wintypes.DWORD(0)
        ok = query(root, None, 0, None, None, ctypes.byref(flags), None, 0)
    except (OSError, AttributeError, TypeError, ValueError, ctypes.ArgumentError):
        raise PermissionError(denied) from None
    # FILE_PERSISTENT_ACLS required; FILE_READ_ONLY_VOLUME forbidden.
    if type(ok) is not int or ok == 0 or not flags.value & 0x8 or flags.value & 0x80000:
        raise PermissionError(denied)


def _storage_descriptor_path_snapshot(path):
    """Observe existing path identities; not handle-bound or race-proof."""
    denied = 'OWNER_STORAGE_DESCRIPTOR_UNAVAILABLE'
    try:
        target = Path(path)
        if not target.is_absolute() or '..' in target.parts or target == target.parent:
            raise PermissionError(denied)
        result = []
        for component in (*reversed(target.parents), target):
            info = component.lstat()
            directory = stat.S_ISDIR(info.st_mode)
            if (getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    or not info.st_ino
                    or (not directory and (component != target
                        or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1))):
                raise PermissionError(denied)
            result.append((info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)))
        return tuple(result)
    except (OSError, TypeError, ValueError):
        raise PermissionError(denied) from None


def _inspect_windows_storage_dacl(path):
    """Read descriptor metadata only from a preflighted, trusted local path.

    A present owner and non-null DACL do not prove private effective access.
    No SID, ACL contents, pointer or permission grant escapes this function.
    """
    denied = 'OWNER_STORAGE_DESCRIPTOR_UNAVAILABLE'
    if os.name != 'nt' or type(path) is not str or '\x00' in path:
        raise PermissionError(denied)
    from .owner_authorization_epoch import _check_windows_storage_name
    parsed = PureWindowsPath(path)
    _check_windows_storage_name(parsed)
    if '..' in parsed.parts:
        raise PermissionError(denied)
    _require_windows_fixed_drive(parsed.anchor)
    path = str(parsed)
    before = _storage_descriptor_path_snapshot(path)
    descriptor = ctypes.c_void_p()
    owner = ctypes.c_void_p()
    dacl = ctypes.c_void_p()
    pointer = ctypes.POINTER(ctypes.c_void_p)
    try:
        kernel = ctypes.WinDLL('kernel32.dll', winmode=0x800)
        security = ctypes.WinDLL('advapi32.dll', winmode=0x800)
        free = kernel.LocalFree
        free.argtypes = [ctypes.c_void_p]
        free.restype = ctypes.c_void_p
        query = security.GetNamedSecurityInfoW
        query.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                          pointer, pointer, pointer, pointer, pointer]
        query.restype = wintypes.DWORD
        control = security.GetSecurityDescriptorControl
        control.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.WORD),
                            ctypes.POINTER(wintypes.DWORD)]
        control.restype = wintypes.BOOL
        try:
            status = query(path, 1, 5, ctypes.byref(owner), None,
                           ctypes.byref(dacl), None, ctypes.byref(descriptor))
            if type(status) is not int or status != 0 or not descriptor.value:
                raise PermissionError(denied)
            flags, revision = wintypes.WORD(), wintypes.DWORD()
            ok = control(descriptor, ctypes.byref(flags), ctypes.byref(revision))
            if type(ok) is not int or ok == 0 or revision.value != 1:
                raise PermissionError(denied)
            present = bool(flags.value & 4)
            if dacl.value and not present:
                raise PermissionError(denied)
            if _storage_descriptor_path_snapshot(path) != before:
                raise PermissionError(denied)
            return (bool(owner.value), present, bool(dacl.value), bool(flags.value & 0x1000))
        finally:
            if descriptor.value and free(descriptor):
                raise PermissionError(denied)
    except (OSError, AttributeError, TypeError, ValueError, ctypes.ArgumentError):
        raise PermissionError(denied) from None


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def _crypt(data, encrypt):
    if os.name != "nt":
        raise OSError("Protected accounts require Windows.")
    if not 0 < len(data) <= 65536:
        raise ValueError("Invalid protected record size.")
    crypt = ctypes.WinDLL("crypt32.dll", winmode=0x800)
    kernel = ctypes.WinDLL("kernel32.dll", winmode=0x800)
    ptr = ctypes.POINTER(_Blob)
    function = crypt.CryptProtectData if encrypt else crypt.CryptUnprotectData
    function.argtypes = [ptr, ctypes.c_void_p, ptr, ctypes.c_void_p, ctypes.c_void_p,
                         wintypes.DWORD, ptr]
    function.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    raw = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    source, output = _Blob(len(data), raw), _Blob()
    try:
        if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(output)):
            raise OSError("Windows could not protect or unlock this account.")
        try:
            return ctypes.string_at(output.data, output.size)
        finally:
            ctypes.memset(output.data, 0, output.size)
            kernel.LocalFree(output.data)
    finally:
        ctypes.memset(raw, 0, len(raw))


_MAX_RECORD = 65536


def _record_bytes(data):
    if type(data) is not bytes or not 0 < len(data) <= _MAX_RECORD:
        raise ValueError("Invalid protected record size.")
    return data


def _file_info(info):
    if (not stat.S_ISREG(info.st_mode) or
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT or
            not 0 < info.st_size <= _MAX_RECORD):
        raise ValueError("Invalid protected account file.")
    return info


def _identity_matches(a, b):
    # Some Windows filesystems expose different path/handle timestamps or
    # unavailable file IDs. Compare size and IDs only when both IDs exist.
    return (a.st_size == b.st_size and
            (not a.st_ino or not b.st_ino or
             (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino)))


def _stable(a, b):
    return (a.st_dev, a.st_ino, a.st_size, a.st_mtime_ns, a.st_ctime_ns) == (
        b.st_dev, b.st_ino, b.st_size, b.st_mtime_ns, b.st_ctime_ns)


def _read_record(path):
    try:
        before = _file_info(path.lstat())
    except FileNotFoundError:
        return None
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    try:
        opened = _file_info(os.fstat(fd))
        if not _identity_matches(before, opened):
            raise ValueError("Protected account file changed.")
        with os.fdopen(fd, "rb", closefd=False) as handle:
            data = handle.read(_MAX_RECORD + 1)
            after = _file_info(os.fstat(fd))
        current = _file_info(path.lstat())
        if (not _stable(opened, after) or not _stable(before, current) or
                not _identity_matches(current, after) or len(data) != after.st_size):
            raise ValueError("Protected account file changed.")
        return _record_bytes(data)
    finally:
        os.close(fd)


def _unique_pairs(pairs):
    record = {}
    for key, value in pairs:
        if key in record:
            raise ValueError("Duplicate account field.")
        record[key] = value
    return record


def _invalid_constant(_value):
    raise ValueError("Invalid account value.")


def _decode_record(data, kind):
    try:
        record = json.loads(_record_bytes(data).decode("utf-8"),
                            object_pairs_hook=_unique_pairs, parse_constant=_invalid_constant)
        if (type(record) is not dict or set(record) != {"kind", "value"} or
                record["kind"] != kind or type(record["value"]) is not dict):
            raise ValueError("Account record mismatch.")
        return record["value"]
    except (ValueError, RecursionError):
        raise ValueError("Invalid protected account record.") from None


class AccountVault:
    def __init__(self, directory):
        self.directory = Path(directory)

    def path(self, kind):
        if kind not in KINDS:
            raise ValueError("Unknown account type.")
        return self.directory / ("account-" + kind + ".dpapi")

    def load(self, kind):
        path = self.path(kind)
        data = _read_record(path)
        if data is None:
            return None
        value = _decode_record(_crypt(data, False), kind)
        return _validate_zoho(value) if kind == "zoho" else value

    def save(self, kind, value, *, before_replace=None):
        """Optionally recheck a trusted raising permit after staging the record."""
        if before_replace is not None and not callable(before_replace):
            raise ValueError("Invalid protected record publication permit.")
        path = self.path(kind)
        if type(value) is not dict:
            raise ValueError("Invalid protected account value.")
        if kind == "zoho":
            _validate_zoho(value)
        try:
            payload = _record_bytes(json.dumps(dict(kind=kind, value=value), allow_nan=False).encode())
        except (TypeError, ValueError, RecursionError):
            raise ValueError("Invalid protected account value.") from None
        encrypted = _record_bytes(_crypt(payload, True))
        with tempfile.NamedTemporaryFile(dir=self.directory, delete=False) as handle:
            temp = Path(handle.name)
            try:
                handle.write(encrypted)
                handle.flush()
                os.fsync(handle.fileno())
            except BaseException:
                handle.close()
                temp.unlink(missing_ok=True)
                raise
        try:
            if before_replace is not None:
                before_replace()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)

    def forget(self, kind):
        self.path(kind).unlink(missing_ok=True)


class _StorageHandleInfo(ctypes.Structure):
    _fields_ = [('attributes', wintypes.DWORD), ('created', wintypes.FILETIME),
                ('accessed', wintypes.FILETIME), ('written', wintypes.FILETIME),
                ('volume', wintypes.DWORD), ('size_high', wintypes.DWORD),
                ('size_low', wintypes.DWORD), ('links', wintypes.DWORD),
                ('index_high', wintypes.DWORD), ('index_low', wintypes.DWORD)]


class _StorageFileIdInfo(ctypes.Structure):
    _fields_ = [('volume', ctypes.c_uint64), ('file_id', ctypes.c_ubyte * 16)]


_WIDE_STORAGE_STAT_IDS = sys.version_info >= (3, 12)


def _inspect_windows_storage_handle_dacl(path, *, _strict_profile=False, _inherited_file_profile=False,
                                         _require_default_owner=False):
    """Read-only diagnostic bound to an open handle; no effective ACL proof.

    Match the identity width used by the supported CPython stat implementation.
    Unsupported or ambiguous identity representations deny. No handle or
    security pointer is returned. The private strict-profile mode returns
    only a boolean diagnostic; it never proves effective access or authority.
    """
    denied = 'OWNER_STORAGE_DESCRIPTOR_UNAVAILABLE'
    if (type(_strict_profile) is not bool or type(_inherited_file_profile) is not bool
            or type(_require_default_owner) is not bool
            or (_require_default_owner and not _strict_profile)
            or (_strict_profile and _inherited_file_profile) or os.name != 'nt'
            or type(path) is not str or '\x00' in path):
        raise PermissionError(denied)
    from .owner_authorization_epoch import _check_windows_storage_name
    parsed = PureWindowsPath(path)
    _check_windows_storage_name(parsed)
    if '..' in parsed.parts:
        raise PermissionError(denied)
    _require_windows_fixed_drive(parsed.anchor)
    path = str(parsed)
    before = _storage_descriptor_path_snapshot(path)
    if _require_default_owner and before[-1][-1] != stat.S_IFDIR:
        raise PermissionError(denied)
    descriptor, owner, dacl = (ctypes.c_void_p() for _ in range(3))
    pointer = ctypes.POINTER(ctypes.c_void_p)
    try:
        kernel = ctypes.WinDLL('kernel32.dll', winmode=0x800)
        security = ctypes.WinDLL('advapi32.dll', winmode=0x800)
        open_file = kernel.CreateFileW
        open_file.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                              ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        open_file.restype = wintypes.HANDLE
        close = kernel.CloseHandle
        close.argtypes = [wintypes.HANDLE]
        close.restype = wintypes.BOOL
        info = kernel.GetFileInformationByHandle
        info.argtypes = [wintypes.HANDLE, ctypes.POINTER(_StorageHandleInfo)]
        info.restype = wintypes.BOOL
        wide_info = kernel.GetFileInformationByHandleEx
        wide_info.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        wide_info.restype = wintypes.BOOL
        free = kernel.LocalFree
        free.argtypes = [ctypes.c_void_p]
        free.restype = ctypes.c_void_p
        query = security.GetSecurityInfo
        query.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                          pointer, pointer, pointer, pointer, pointer]
        query.restype = wintypes.DWORD
        control = security.GetSecurityDescriptorControl
        control.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.WORD),
                            ctypes.POINTER(wintypes.DWORD)]
        control.restype = wintypes.BOOL
        # READ_CONTROL | FILE_READ_ATTRIBUTES; share read/write, not delete;
        # OPEN_EXISTING; BACKUP_SEMANTICS | OPEN_REPARSE_POINT. No privilege changes.
        handle = open_file(path, 0x20080, 3, None, 3, 0x02200000, None)
        if not handle or handle == ctypes.c_void_p(-1).value:
            raise PermissionError(denied)
        try:
            def check_identity():
                value = _StorageHandleInfo()
                if not info(handle, ctypes.byref(value)):
                    raise PermissionError(denied)
                directory = bool(value.attributes & 0x10)
                index = (value.index_high << 32) | value.index_low
                extended = _StorageFileIdInfo()
                if not wide_info(handle, 18, ctypes.byref(extended), ctypes.sizeof(extended)):
                    raise PermissionError(denied)
                full_index = int.from_bytes(bytes(extended.file_id), 'little')
                if not full_index:
                    raise PermissionError(denied)
                if _WIDE_STORAGE_STAT_IDS:
                    observed = (extended.volume, full_index)
                else:
                    if not index or full_index != index:
                        raise PermissionError(denied)
                    observed = (value.volume, index)
                if (value.attributes & 0x400
                        or (not directory and value.links != 1)
                        or (*observed, stat.S_IFDIR if directory else stat.S_IFREG) != before[-1]):
                    raise PermissionError(denied)
                return (extended.volume, full_index)
            opened_identity = check_identity()
            try:
                status = query(handle, 1, 5, ctypes.byref(owner), None,
                               ctypes.byref(dacl), None, ctypes.byref(descriptor))
                if type(status) is not int or status != 0 or not descriptor.value:
                    raise PermissionError(denied)
                flags, revision = wintypes.WORD(), wintypes.DWORD()
                if not control(descriptor, ctypes.byref(flags), ctypes.byref(revision)) or revision.value != 1:
                    raise PermissionError(denied)
                present = bool(flags.value & 4)
                if dacl.value and not present:
                    raise PermissionError(denied)
                profile = False
                if _strict_profile:
                    profile = _native_profile(
                        owner, dacl, protected=present and bool(flags.value & 0x1000),
                        directory=before[-1][-1] == stat.S_IFDIR,
                        **({'require_default_owner': True} if _require_default_owner else {}))
                    if type(profile) is not bool:
                        raise PermissionError(denied)
                elif _inherited_file_profile:
                    # Separate, narrow diagnostic for a transaction-created file.
                    # Never admit this mode for directories or the primary store.
                    if present and before[-1][-1] == stat.S_IFREG:
                        profile = _native_profile(
                            owner, dacl, protected=bool(flags.value & 0x1000),
                            directory=False, inherited_file=True)
                    if type(profile) is not bool:
                        raise PermissionError(denied)
                if check_identity() != opened_identity:
                    raise PermissionError(denied)
                if _storage_descriptor_path_snapshot(path) != before:
                    raise PermissionError(denied)
                if _strict_profile or _inherited_file_profile:
                    return profile
                return (bool(owner.value), present, bool(dacl.value), bool(flags.value & 0x1000))
            finally:
                if descriptor.value and free(descriptor):
                    raise PermissionError(denied)
        finally:
            if not close(handle):
                raise PermissionError(denied)
    except (OSError, AttributeError, TypeError, ValueError, ctypes.ArgumentError):
        raise PermissionError(denied) from None


_OWNER_ACL_FULL = 0x1F01FF  # FILE_ALL_ACCESS, without generic or maximum-allowed bits
_OWNER_ACL_SYSTEM = bytes.fromhex('010100000000000512000000')  # S-1-5-18
_OWNER_ACL_ADMINS = bytes.fromhex('01020000000000052000000020020000')  # S-1-5-32-544


def _owner_acl_valid_sid(value):
    return (type(value) is bytes and 12 <= len(value) <= 68
            and value[0] == 1 and 1 <= value[1] <= 15
            and len(value) == 8 + 4 * value[1])


def _owner_acl_parse_allow_ace(raw):
    if type(raw) is not bytes or not 20 <= len(raw) <= 76:
        return None
    kind, flags, size, mask = struct.unpack_from('<BBHI', raw)
    who = raw[8:]
    if kind != 0 or size != len(raw) or not _owner_acl_valid_sid(who):
        return None
    return who, flags, mask


def _matches_owner_acl_profile(*, owner_sid, process_sid, protected, directory, entries, inherited_file=False):
    """Match a deliberately narrow profile; inputs must be trusted observations."""
    if (type(inherited_file) is not bool or type(directory) is not bool
            or (inherited_file and (protected is not False or directory))
            or (not inherited_file and protected is not True)
            or not _owner_acl_valid_sid(owner_sid) or not _owner_acl_valid_sid(process_sid)
            or owner_sid != process_sid or owner_sid in (_OWNER_ACL_SYSTEM, _OWNER_ACL_ADMINS)
            or type(entries) is not tuple or not 1 <= len(entries) <= 3):
        return False
    allowed = {owner_sid, _OWNER_ACL_SYSTEM, _OWNER_ACL_ADMINS}
    seen = set()
    required_flags = 16 if inherited_file else (3 if directory else 0)  # INHERITED_ACE or OI|CI
    for raw in entries:
        parsed = _owner_acl_parse_allow_ace(raw)
        if parsed is None:
            return False
        who, flags, mask = parsed
        if who not in allowed or who in seen or flags != required_flags or mask != _OWNER_ACL_FULL:
            return False
        seen.add(who)
    return owner_sid in seen


def _require_unimpersonated_thread(kernel, security):
    """Deny impersonation or indeterminate thread identity; never change a token."""
    denied = 'OWNER_STORAGE_ACL_PROFILE_UNAVAILABLE'
    try:
        current = kernel.GetCurrentThread
        current.argtypes, current.restype = [], wintypes.HANDLE
        query = security.OpenThreadToken
        query.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL,
                          ctypes.POINTER(wintypes.HANDLE)]
        query.restype = wintypes.BOOL
        close = kernel.CloseHandle
        close.argtypes, close.restype = [wintypes.HANDLE], wintypes.BOOL
        token = wintypes.HANDLE()
        thread = current()
        if not thread:
            raise PermissionError(denied)
        ctypes.set_last_error(0)
        result = query(thread, 8, True, ctypes.byref(token))  # TOKEN_QUERY
        error = ctypes.get_last_error()
        if result:
            if token.value:
                close(token)
            raise PermissionError(denied)
        if type(result) is not int or token.value or error != 1008:  # ERROR_NO_TOKEN
            raise PermissionError(denied)
    except (OSError, AttributeError, TypeError, ValueError, ctypes.ArgumentError):
        raise PermissionError(denied) from None


def _require_no_restricting_sids(security, token):
    """Reject restricting SID lists and ambiguous native results; not full token proof."""
    denied = 'OWNER_STORAGE_ACL_PROFILE_UNAVAILABLE'
    try:
        query = security.IsTokenRestricted
        query.argtypes, query.restype = [wintypes.HANDLE], wintypes.BOOL
        ctypes.set_last_error(0)
        result = query(token)
        error = ctypes.get_last_error()
        if type(result) is not int or result != 0 or type(error) is not int or error != 0:
            raise PermissionError(denied)
    except (OSError, AttributeError, TypeError, ValueError, ctypes.ArgumentError):
        raise PermissionError(denied) from None


def _native_profile(owner, dacl, *, protected, directory, inherited_file=False,
                    require_default_owner=False):
    """Inspect live OS-owned pointers before their caller frees the descriptor.

    Private Windows adapter, no security mutation, token duplication or SID
    output. Native query failure denies; a well-formed nonmatching profile is
    False. Never call with untrusted pointer values.
    """
    if (type(inherited_file) is not bool or type(directory) is not bool
            or type(require_default_owner) is not bool
            or (require_default_owner and (inherited_file or not directory))
            or (inherited_file and (protected is not False or directory))
            or (not inherited_file and protected is not True)
            or not owner.value or not dacl.value):
        return False
    denied = 'OWNER_STORAGE_ACL_PROFILE_UNAVAILABLE'

    def bind(dll, name, args, result):
        fn = getattr(dll, name)
        fn.argtypes, fn.restype = args, result
        return fn

    try:
        kernel = ctypes.WinDLL('kernel32.dll', winmode=0x800, use_last_error=True)
        security = ctypes.WinDLL('advapi32.dll', winmode=0x800, use_last_error=True)
        _require_unimpersonated_thread(kernel, security)
        ptr = ctypes.c_void_p
        dword = wintypes.DWORD
        bool_t = wintypes.BOOL
        valid_sid = bind(security, 'IsValidSid', [ptr], bool_t)
        sid_length = bind(security, 'GetLengthSid', [ptr], dword)

        def sid_bytes(address, *, bounds=None):
            if not address or (bounds is not None and not bounds[0] <= address <= bounds[1] - 8):
                raise PermissionError(denied)
            # Bound the SID using its fixed header before asking native APIs to
            # validate it. The descriptor pointer itself is OS-owned.
            head = ctypes.string_at(address, 8)
            if head[0] != 1 or not 1 <= head[1] <= 15:
                raise PermissionError(denied)
            size = 8 + 4 * head[1]
            if bounds is not None and address + size > bounds[1]:
                raise PermissionError(denied)
            if not valid_sid(address) or sid_length(address) != size:
                raise PermissionError(denied)
            return ctypes.string_at(address, size)

        owner_sid = sid_bytes(owner.value)
        if owner_sid in (_OWNER_ACL_SYSTEM, _OWNER_ACL_ADMINS):
            return False
        process = bind(kernel, 'GetCurrentProcess', [], wintypes.HANDLE)
        close = bind(kernel, 'CloseHandle', [wintypes.HANDLE], bool_t)
        open_token = bind(security, 'OpenProcessToken', [wintypes.HANDLE, dword,
                          ctypes.POINTER(wintypes.HANDLE)], bool_t)
        token_info = bind(security, 'GetTokenInformation', [wintypes.HANDLE,
                          ctypes.c_int, ptr, dword, ctypes.POINTER(dword)], bool_t)
        token = wintypes.HANDLE()
        if not open_token(process(), 8, ctypes.byref(token)) or not token.value:
            raise PermissionError(denied)
        try:
            _require_no_restricting_sids(security, token)
            class TokenUser(ctypes.Structure):
                _fields_ = [('sid', ptr), ('attributes', dword)]

            needed = dword()
            ctypes.set_last_error(0)
            if (token_info(token, 1, None, 0, ctypes.byref(needed))
                    or ctypes.get_last_error() != 122
                    or not ctypes.sizeof(TokenUser) <= needed.value <= 65536):
                raise PermissionError(denied)
            buffer = ctypes.create_string_buffer(needed.value)
            used = dword()
            if (not token_info(token, 1, buffer, len(buffer), ctypes.byref(used))
                    or not ctypes.sizeof(TokenUser) <= used.value <= len(buffer)):
                raise PermissionError(denied)
            user = TokenUser.from_buffer(buffer)
            start = ctypes.addressof(buffer)
            process_sid = sid_bytes(user.sid, bounds=(start + ctypes.sizeof(TokenUser), start + used.value))
            if require_default_owner:
                # TokenOwner (4) identifies the owner of newly created objects.
                # Check before SQLite creates an enrollment journal; do not
                # change token state or reveal either SID.
                needed = dword()
                ctypes.set_last_error(0)
                if (token_info(token, 4, None, 0, ctypes.byref(needed))
                        or ctypes.get_last_error() != 122
                        or not ctypes.sizeof(ptr) <= needed.value <= 65536):
                    raise PermissionError(denied)
                owner_buffer = ctypes.create_string_buffer(needed.value)
                used = dword()
                if (not token_info(token, 4, owner_buffer, len(owner_buffer), ctypes.byref(used))
                        or not ctypes.sizeof(ptr) <= used.value <= len(owner_buffer)):
                    raise PermissionError(denied)
                start = ctypes.addressof(owner_buffer)
                default_sid = sid_bytes(ptr.from_buffer(owner_buffer).value,
                                        bounds=(start + ctypes.sizeof(ptr), start + used.value))
                if default_sid != process_sid:
                    return False
        finally:
            if not close(token):
                raise PermissionError(denied)
        if owner_sid != process_sid:
            return False

        class AclSize(ctypes.Structure):
            _fields_ = [('count', dword), ('used', dword), ('free', dword)]

        valid_acl = bind(security, 'IsValidAcl', [ptr], bool_t)
        acl_info = bind(security, 'GetAclInformation', [ptr, ptr, dword, ctypes.c_int], bool_t)
        get_ace = bind(security, 'GetAce', [ptr, dword, ctypes.POINTER(ptr)], bool_t)
        size = AclSize()
        if (not valid_acl(dacl) or not acl_info(dacl, ctypes.byref(size), ctypes.sizeof(size), 2)
                or not 8 <= size.used <= 65535):
            raise PermissionError(denied)
        if not 1 <= size.count <= 3:
            return False
        entries = []
        end = dacl.value + size.used
        cursor = dacl.value + 8
        for index in range(size.count):
            address = ptr()
            if (not get_ace(dacl, index, ctypes.byref(address)) or not address.value
                    or address.value != cursor or cursor > end - 4):
                raise PermissionError(denied)
            kind, _, length = struct.unpack('<BBH', ctypes.string_at(address.value, 4))
            if kind != 0 or not 20 <= length <= 76:
                return False
            if address.value + length > end:
                raise PermissionError(denied)
            entries.append(ctypes.string_at(address.value, length))
            cursor += length
        if cursor != end:
            raise PermissionError(denied)
        _require_unimpersonated_thread(kernel, security)
        return _matches_owner_acl_profile(owner_sid=owner_sid, process_sid=process_sid,
                               protected=protected, directory=directory, entries=tuple(entries),
                               inherited_file=inherited_file)
    except (OSError, AttributeError, TypeError, ValueError, ctypes.ArgumentError):
        raise PermissionError(denied) from None
