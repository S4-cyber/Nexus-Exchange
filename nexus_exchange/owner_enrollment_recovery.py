"""Private offline checkpoint for one disabled Windows enrollment.

Requires an independently authenticated owner, exclusive access and a
dedicated protected directory. No activation, retry, login or UI entry point.
A refusal may leave an incomplete record or a committed disabled enrollment.
Preserve both for separate review. Never overwrite or recreate a lost plan.
"""
from hashlib import sha256
from hmac import compare_digest
import json
import os
from pathlib import Path
import sqlite3
import stat

from . import account_vault, owner_atomic_enrollment as enrollment, owner_passphrase
from .owner_authorization_epoch import _subject

_RECORD = 'owner-atomic.plan.dpapi'
_VERSION = b'nexus-disabled-owner-plan-v1\x00'
_ERRORS = (OSError, sqlite3.Error, ValueError, TypeError, MemoryError, OverflowError)
_DENIED = enrollment._DENIED


def _record_pin(record, database_pin):
    """Require the original protected parent and a regular inherited file."""
    name = str(record)
    pin = account_vault._storage_descriptor_path_snapshot(name)
    if (pin[:-1] != database_pin[:-1] or pin[-1][-1] != stat.S_IFREG
            or account_vault._inspect_windows_storage_handle_dacl(
                name, _inherited_file_profile=True) is not True
            or account_vault._storage_descriptor_path_snapshot(name) != pin):
        raise PermissionError(_DENIED)
    return pin


def _binding(root, subject, database_pin, record_pin):
    # Recompute the binding from live observations and the caller's subject.
    # No file path, user-provided subject or file identity is decoded from disk.
    observed = json.dumps([str(root), subject, database_pin, record_pin],
                          ensure_ascii=True, separators=(',', ':')).encode('ascii')
    return _VERSION + sha256(observed).digest()


def _require_sealed_checkpoint(root, database_pin, expected):
    """Check the previously verified ciphertext within the owned transaction.

    Do not decrypt or re-observe the database as an ordinary read while its
    rollback journal is active. This is an observation, not a storage lock.
    """
    if type(expected) is not tuple or len(expected) != 2:
        raise PermissionError(_DENIED)
    record_pin, sealed = expected
    record = root / _RECORD
    if (_record_pin(record, database_pin) != record_pin
            or not compare_digest(account_vault._record_bytes(account_vault._read_record(record)),
                                  account_vault._record_bytes(sealed))
            or _record_pin(record, database_pin) != record_pin):
        raise PermissionError(_DENIED)


def _read_checkpoint(root, subject, *, preparing=False):
    _subject(subject)
    if not root.is_absolute() or '..' in root.parts or root == root.parent:
        raise PermissionError(_DENIED)
    database = root / 'owner-atomic.sqlite3'
    record = root / _RECORD
    pin = enrollment._observe_native_atomic_target(database, require_default_owner=preparing)
    record_pin = _record_pin(record, pin)
    sealed = account_vault._record_bytes(account_vault._read_record(record))
    payload = account_vault._record_bytes(account_vault._crypt(sealed, False))
    expected = _binding(root, subject, pin, record_pin)
    if (len(payload) != len(expected) + 32 or not compare_digest(payload[:-32], expected)
            or _record_pin(record, pin) != record_pin
            or enrollment._observe_native_atomic_target(
                database, require_default_owner=preparing) != pin):
        raise PermissionError(_DENIED)
    return enrollment._NativeEnrollmentPlan(root, subject, pin, payload[-32:]), record_pin, sealed


def _provision_recoverable_native_owner(directory, subject, passphrase):
    """Write and independently read back a new protected plan before SQLite."""
    try:
        owner_passphrase._inputs(subject, passphrase)
        plan = enrollment._prepare_native_enrollment(directory, subject)
        record = plan.directory / _RECORD
        # Exclusive creation. A partial checkpoint blocks another enrollment.
        with record.open('xb') as stream:
            record_pin = _record_pin(record, plan.pin)
            payload = _binding(plan.directory, subject, plan.pin, record_pin) + plan.salt
            sealed = account_vault._record_bytes(account_vault._crypt(payload, True))
            if stream.write(sealed) != len(sealed):
                raise PermissionError(_DENIED)
            stream.flush()
            os.fsync(stream.fileno())
        expected = (plan, record_pin, sealed)
        if _read_checkpoint(plan.directory, subject, preparing=True) != expected:
            raise PermissionError(_DENIED)
        enrollment._provision_disabled_native_owner(plan, passphrase,
                                                     _checkpoint=(record_pin, sealed))
        if _read_checkpoint(plan.directory, subject) != expected:
            raise PermissionError(_DENIED)
    except _ERRORS:
        raise PermissionError(_DENIED) from None


def _review_recoverable_native_owner(directory, subject, passphrase):
    """Review the original disabled state from disk without an in-memory plan.

    The caller must establish the original directory and subject independently.
    File observations cannot prove continuous protection or prevent rollback.
    """
    try:
        root = Path(directory)
        expected = _read_checkpoint(root, subject)
        enrollment._review_disabled_native_owner(expected[0], passphrase)
        if _read_checkpoint(root, subject) != expected:
            raise PermissionError(_DENIED)
    except _ERRORS:
        raise PermissionError(_DENIED) from None
