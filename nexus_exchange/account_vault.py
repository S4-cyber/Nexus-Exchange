"""Small, per-Windows-user protected records. No plaintext fallback."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path, PureWindowsPath
import tempfile
import stat
import sys
import re

KINDS = ("bank", "docusign", "sam", "zoho")
_ZOHO_FIELDS = frozenset({"version", "region", "email", "client_id", "client_secret", "refresh_token"})
_ZOHO_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_ZOHO_CREDENTIAL = re.compile(r"[A-Za-z0-9._~-]{1,4096}")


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

    def save(self, kind, value):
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


def _inspect_windows_storage_handle_dacl(path):
    """Read-only diagnostic bound to an open handle; no effective ACL proof.

    Match the identity width used by the supported CPython stat implementation.
    Unsupported or ambiguous identity representations deny. No handle or
    security pointer is returned.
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
                if check_identity() != opened_identity:
                    raise PermissionError(denied)
                if _storage_descriptor_path_snapshot(path) != before:
                    raise PermissionError(denied)
                return (bool(owner.value), present, bool(dacl.value), bool(flags.value & 0x1000))
            finally:
                if descriptor.value and free(descriptor):
                    raise PermissionError(denied)
        finally:
            if not close(handle):
                raise PermissionError(denied)
    except (OSError, AttributeError, TypeError, ValueError, ctypes.ArgumentError):
        raise PermissionError(denied) from None
