"""Offline, write-once DPAPI key candidate for a single SAM research ledger.

An owner-controlled directory and serialized first-use provisioning are required.
This module is not wired to runtime admission, migration, or network dispatch.
"""
import os
from pathlib import Path
import stat

from .account_vault import _crypt, _read_record, _record_bytes, _stable

_DOMAIN = b'nexus.sam-registration-binding.v1\0'
_LEDGER = 'sam-registration-budget.sqlite3'
_KEY = 'sam-registration-binding.dpapi'


def _exists(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def _ordinary(info, directory=False):
    if (not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or (not directory and info.st_nlink != 1)):
        raise ValueError('SAM_BINDING_KEY_PATH_INVALID')
    return info


class RegistrationKeyVault:
    """Explicit first-use creation; never silently regenerate or rotate a key.

    Protects a random request-binding secret with current-user Windows DPAPI.
    A failed write may leave a record that requires manual recovery. Never
    remove it to retry. No plaintext fallback, auto-repair or authority grant.
    """
    def __init__(self, directory):
        self.directory = Path(directory)
        self.path = self.directory / _KEY
        self.ledger_path = self.directory / _LEDGER

    def _check_new(self):
        _ordinary(self.directory.lstat(), directory=True)
        if _exists(self.path):
            raise FileExistsError('SAM_BINDING_KEY_EXISTS')
        if any(_exists(self.directory / (_LEDGER + suffix))
               for suffix in ('', '-journal', '-wal', '-shm')):
            raise PermissionError('SAM_BINDING_KEY_EXISTING_LEDGER')

    def initialize(self, *, approved=None):
        """Explicit offline first use, before provisioning the only ledger."""
        if approved is not True:
            raise PermissionError('SAM_BINDING_KEY_CONSENT_REQUIRED')
        self._check_new()
        encrypted = _record_bytes(_crypt(_DOMAIN + os.urandom(32), True))
        self._check_new()
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0)
        try:
            fd = os.open(self.path, flags, 0o600)
        except FileExistsError:
            raise FileExistsError('SAM_BINDING_KEY_EXISTS') from None
        try:
            remaining = memoryview(encrypted)
            while remaining:
                written = os.write(fd, remaining)
                if written <= 0:
                    raise OSError('SAM_BINDING_KEY_WRITE_FAILED')
                remaining = remaining[written:]
            os.fsync(fd)
        finally:
            os.close(fd)

    def load(self):
        """Unlock only an existing protected record for a trusted local caller."""
        _ordinary(self.directory.lstat(), directory=True)
        try:
            before = _ordinary(self.path.lstat())
            encrypted = _read_record(self.path)
            after = _ordinary(self.path.lstat())
        except FileNotFoundError:
            raise FileNotFoundError('SAM_BINDING_KEY_MISSING') from None
        if encrypted is None or not _stable(before, after):
            raise ValueError('SAM_BINDING_KEY_CHANGED')
        raw = _crypt(encrypted, False)
        if (type(raw) is not bytes or len(raw) != len(_DOMAIN) + 32
                or not raw.startswith(_DOMAIN)):
            raise ValueError('SAM_BINDING_KEY_RECORD_INVALID')
        return raw[len(_DOMAIN):]
