"""Bounded, read-only intake of explicitly selected licensing evidence.

Detect observed mutations, not issuer authenticity or hostile-filesystem races.
The owner must choose files under trusted local directory ancestors. Two reads
are not an atomic filesystem snapshot; no document contents are retained here.
"""
from hashlib import sha256
import os
from pathlib import Path
import stat
import sys

MAX_EVIDENCE_BYTES = 8 * 1024 * 1024
_BLOCK = 64 * 1024
_REPARSE = getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)
_ERROR = 'Invalid or changed selected licensing file.'


def _plain(info, limit, *, path_entry):
    if not stat.S_ISREG(info.st_mode) or not 1 <= info.st_size <= limit:
        raise ValueError(_ERROR)
    links = info.st_nlink
    if links != 1 and not (sys.platform == 'win32' and not path_entry and links == 0):
        raise ValueError(_ERROR)
    # Windows may omit attributes on an open descriptor. Require valid
    # attributes on the path itself, and reject any observed reparse point.
    attrs = getattr(info, 'st_file_attributes', None)
    if attrs is None:
        if sys.platform == 'win32' and path_entry:
            raise ValueError(_ERROR)
    elif type(attrs) is not int or attrs < 0 or attrs & _REPARSE:
        raise ValueError(_ERROR)
    return info


def _stamp(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
            info.st_ctime_ns, info.st_nlink)


def _matches(path_info, opened):
    return (path_info.st_size == opened.st_size and
            (not path_info.st_ino or not opened.st_ino or
             (path_info.st_dev, path_info.st_ino) == (opened.st_dev, opened.st_ino)))


def _read_once(path, limit):
    initial = _plain(path.lstat(), limit, path_entry=True)
    flags = (os.O_RDONLY | getattr(os, 'O_BINARY', 0) |
             getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
    fd = os.open(path, flags)
    try:
        opened = _plain(os.fstat(fd), limit, path_entry=False)
        if not _matches(initial, opened):
            raise ValueError(_ERROR)
        data = bytearray()
        while len(data) <= initial.st_size:
            part = os.read(fd, min(_BLOCK, initial.st_size + 1 - len(data)))
            if not part:
                break
            data.extend(part)
        after = _plain(os.fstat(fd), limit, path_entry=False)
        final = _plain(path.lstat(), limit, path_entry=True)
        if (len(data) != initial.st_size or _stamp(opened) != _stamp(after) or
                _stamp(initial) != _stamp(final) or not _matches(final, after)):
            raise ValueError(_ERROR)
        return bytes(data), _stamp(final)
    finally:
        os.close(fd)


def read_local(path, limit):
    """Return bytes only if two bounded observations agree; no writes or parsing."""
    if type(limit) is not int or not 1 <= limit <= MAX_EVIDENCE_BYTES:
        raise ValueError(_ERROR)
    path = Path(path)
    if (not path.is_absolute() or str(path).startswith(('//', '\\\\')) or
            '..' in path.parts or (sys.platform == 'win32' and
            any(':' in part for part in path.parts[1:]))):
        raise ValueError(_ERROR)
    try:
        first, stamp = _read_once(path, limit)
        second, after = _read_once(path, limit)
        if first != second or stamp != after:
            raise ValueError(_ERROR)
        return first
    except OSError:
        raise ValueError(_ERROR) from None


def require_digest(path, limit, expected):
    """Re-read the selected bytes after review, before committing a local record."""
    if (type(expected) is not str or len(expected) != 64 or
            any(c not in '0123456789abcdef' for c in expected)):
        raise ValueError(_ERROR)
    if sha256(read_local(path, limit)).hexdigest() != expected:
        raise ValueError(_ERROR)
