"""Read-only preflight of a pinned current Windows preview ZIP.

Obtain the SHA-256 independently from trusted CI artifact metadata. No
extraction, decompression, execution, signature validation or release approval.
"""
import argparse
import hashlib
import json
import os
import re
import stat
from pathlib import Path
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile


MAX_ARCHIVE_BYTES = 160 * 1024 * 1024
MEMBERS = frozenset(('NexusExchange.exe', 'SHA256.txt', 'GENESIS.json',
                     'PREVIEW.json', 'BUILD-INVENTORY.json', 'SOURCE-REVIEW.json'))


def _identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _regular(info):
    return (stat.S_ISREG(info.st_mode) and not
            getattr(info, 'st_file_attributes', 0) &
            getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0))


def verify_archive(path, *, expected_sha256):
    """Check raw archive pin and exact v2 member inventory without extraction."""
    if type(expected_sha256) is not str or not re.fullmatch('[0-9a-f]{64}', expected_sha256):
        raise ValueError('independent archive SHA-256 required')
    path = Path(path)
    try:
        initial = path.lstat()
        if not _regular(initial) or not 1 <= initial.st_size <= MAX_ARCHIVE_BYTES:
            raise ValueError('invalid preview archive size or type')
        flags = (os.O_RDONLY | getattr(os, 'O_BINARY', 0) |
                 getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
        with os.fdopen(os.open(path, flags), 'rb') as handle:
            before = os.fstat(handle.fileno())
            # Path and handle stat fields can differ on Windows. Compare
            # size and available file IDs across APIs, then full stability
            # within each API below (as in preview_bundle._read).
            if (not _regular(before) or before.st_size != initial.st_size or
                    (initial.st_ino and before.st_ino and
                     (initial.st_dev, initial.st_ino) != (before.st_dev, before.st_ino))):
                raise ValueError('preview archive changed')
            digest = hashlib.sha256()
            size = 0
            while True:
                chunk = handle.read(65536)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_ARCHIVE_BYTES:
                    raise ValueError('preview archive too large')
                digest.update(chunk)
            if size != initial.st_size or digest.hexdigest() != expected_sha256:
                raise ValueError('preview archive digest mismatch')
            # Parse only after the independently supplied digest matches.
            handle.seek(0)
            with ZipFile(handle, 'r') as archive:
                entries = archive.infolist()
                if len(entries) != len(MEMBERS) or {e.filename for e in entries} != MEMBERS:
                    raise ValueError('unexpected preview archive member inventory')
                for entry in entries:
                    mode = stat.S_IFMT(entry.external_attr >> 16) if entry.create_system == 3 else 0
                    limit = 128 * 1024 * 1024 if entry.filename == 'NexusExchange.exe' else 2 * 1024 * 1024
                    if (entry.orig_filename != entry.filename or entry.is_dir() or
                            mode not in (0, stat.S_IFREG) or entry.external_attr & 0x410 or
                            entry.flag_bits & 1 or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED) or
                            not 1 <= entry.file_size <= limit):
                        raise ValueError('invalid preview archive member metadata')
            after = os.fstat(handle.fileno())
            final = path.lstat()
            if (not _regular(after) or not _regular(final) or
                    _identity(before) != _identity(after) or
                    _identity(initial) != _identity(final)):
                raise ValueError('preview archive changed')
    except (OSError, BadZipFile, UnicodeError, NotImplementedError):
        raise ValueError('preview archive unavailable or invalid') from None
    return dict(archive_sha256=expected_sha256, archive_bytes=size, members=sorted(MEMBERS),
                release_eligible=False, publisher_authenticated=False, external_authority=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive')
    parser.add_argument('--sha256', required=True, help='Independent CI archive digest (64 lowercase hex characters)')
    args = parser.parse_args()
    try:
        result = verify_archive(args.archive, expected_sha256=args.sha256)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()
