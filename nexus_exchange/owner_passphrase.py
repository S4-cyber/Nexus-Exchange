"""Candidate local passphrase verification, not a role grant or action permit.

Trusted enrollment and private OS-protected storage are prerequisites. Never
expose this store to agents. No recovery, login UI, network, or session issuance.
"""
from contextlib import contextmanager
from hashlib import scrypt
from hmac import compare_digest
from pathlib import Path
from secrets import token_bytes
import os
import re
import sqlite3
import stat

from .owner_authorization_epoch import (_bounded_owner_schema, _check_windows_fixed_storage,
                                        _configure_owner_connection, _observe_owner_store)

_DENIED = 'OWNER_PASSPHRASE_UNAVAILABLE'
_SCHEMA = ('CREATE TABLE owner_passphrase (slot INTEGER PRIMARY KEY CHECK(slot=1), '
           'subject TEXT NOT NULL, salt BLOB NOT NULL, verifier BLOB NOT NULL, '
           'failures INTEGER NOT NULL CHECK(failures BETWEEN 0 AND 3))')


def _inputs(subject, passphrase):
    if (type(subject) is not str or len(subject) != 32
            or re.fullmatch('[0-9a-f]{32}', subject) is None
            or type(passphrase) is not str or not 15 <= len(passphrase) <= 256):
        raise PermissionError(_DENIED)
    try:
        return passphrase.encode('utf-8', errors='strict')
    except UnicodeError:
        raise PermissionError(_DENIED) from None


def _derive(secret, salt):
    return scrypt(secret, salt=salt, n=2**17, r=8, p=1,
                  maxmem=256*1024*1024, dklen=32)


def _check_credential_path(path, *, creating):
    """Reject visible path redirections; caller still needs private OS storage."""
    if os.name == 'nt':
        _check_windows_fixed_storage(path)
    if '..' in path.parts:
        raise PermissionError(_DENIED)
    for component in reversed(path.parents):
        info = component.lstat()
        if (not stat.S_ISDIR(info.st_mode)
                or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise PermissionError(_DENIED)
    for suffix in ('', '-journal', '-wal', '-shm'):
        candidate = path.with_name(path.name + suffix)
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            if not creating and not suffix:
                raise PermissionError(_DENIED) from None
            continue
        if (creating or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise PermissionError(_DENIED)


class OwnerPassphraseStore:
    """One explicitly enrolled subject, three consecutive completed failures.

    Successful verification resets the counter in the same write transaction.
    At lockout even a correct phrase denies. No implicit reset or re-enrollment.
    A successful check proves knowledge of the enrolled secret only. A trusted
    controller must separately verify role generation, issue fresh login state,
    and enforce runtime policy. No protection against privileged file rollback.
    """
    def __init__(self, path):
        self._path = Path(path).absolute()

    @contextmanager
    def _write(self):
        db = None
        try:
            observed = _observe_owner_store(self._path, _check_credential_path)
            db = sqlite3.connect(self._path.as_uri() + '?mode=rw', uri=True,
                                 timeout=10, isolation_level=None)
            _configure_owner_connection(db, write=True, denied=_DENIED)
            db.execute('BEGIN IMMEDIATE')
            if db.execute('PRAGMA journal_mode').fetchone()[0] not in ('delete', 'truncate', 'persist', 'wal'):
                raise PermissionError(_DENIED)
            if _observe_owner_store(self._path, _check_credential_path) != observed:
                raise PermissionError(_DENIED)
            yield db
            if _observe_owner_store(self._path, _check_credential_path) != observed:
                raise PermissionError(_DENIED)
            db.commit()
            # Close before the last observation: a replacement during commit
            # or connection teardown must not return a successful result.
            # A denied write may already have committed; never auto-retry.
            db.close()
            db = None
            if _observe_owner_store(self._path, _check_credential_path) != observed:
                raise PermissionError(_DENIED)
        except (OSError, sqlite3.Error, ValueError, MemoryError):
            raise PermissionError(_DENIED) from None
        finally:
            if db is not None:
                db.close()

    @staticmethod
    def _read(db, subject):
        if _bounded_owner_schema(db, limit=2) != [
                ('table', 'owner_passphrase', _SCHEMA)]:
            raise PermissionError(_DENIED)
        rows = db.execute("""SELECT
            CASE WHEN typeof(slot)='integer' THEN slot END,
            CASE WHEN typeof(subject)='text' AND length(CAST(subject AS BLOB))<=64
                 AND length(subject)=32 AND instr(subject,char(0))=0 THEN subject END,
            CASE WHEN typeof(salt)='blob' AND length(salt)=32 THEN salt END,
            CASE WHEN typeof(verifier)='blob' AND length(verifier)=32 THEN verifier END,
            CASE WHEN typeof(failures)='integer' THEN failures END
            FROM main.owner_passphrase LIMIT 2""").fetchall()
        if len(rows) != 1:
            raise PermissionError(_DENIED)
        slot, actual, salt, verifier, failures = rows[0]
        if (type(slot) is not int or slot != 1 or actual != subject
                or type(salt) is not bytes or type(verifier) is not bytes
                or type(failures) is not int or not 0 <= failures <= 3):
            raise PermissionError(_DENIED)
        return salt, verifier, failures

    def initialize(self, subject, passphrase):
        """Explicit trusted enrollment only; never replace an existing file."""
        secret = _inputs(subject, passphrase)
        try:
            _check_credential_path(self._path, creating=True)
            salt = token_bytes(32)
            verifier = _derive(secret, salt)
            _check_credential_path(self._path, creating=True)
            os.close(os.open(self._path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            with self._write() as db:
                db.execute(_SCHEMA)
                db.execute('INSERT INTO main.owner_passphrase VALUES (1, ?, ?, ?, 0)',
                           (subject, salt, verifier))
                if self._read(db, subject) != (salt, verifier, 0):
                    raise PermissionError(_DENIED)
        except (OSError, ValueError, MemoryError):
            raise PermissionError(_DENIED) from None

    def verify(self, subject, passphrase):
        """Return None on match, generic denial otherwise; never issue authority."""
        secret = _inputs(subject, passphrase)
        with self._write() as db:
            salt, verifier, failures = self._read(db, subject)
            if failures == 3:
                raise PermissionError(_DENIED)
            matched = compare_digest(_derive(secret, salt), verifier)
            count = 0 if matched else failures + 1
            changed = db.execute('UPDATE main.owner_passphrase SET failures=? WHERE slot=1', (count,))
            if changed.rowcount != 1 or self._read(db, subject) != (salt, verifier, count):
                raise PermissionError(_DENIED)
        # A mismatch is reported only after its durable counter update commits.
        if not matched:
            raise PermissionError(_DENIED)

    def verify_for_epoch(self, epoch, subject, passphrase):
        """Verify a secret against one unchanged enabled role generation.

        Trusted desktop code only. Returns the observed generation, not a
        login, session or permit. The caller must issue a fresh login pinned
        to this exact generation and recheck it during admission. The two
        stores are not an atomic authorization boundary. Observed path identities
        must remain unchanged; this is not handle binding or rollback protection.
        """
        from .owner_authorization_epoch import OwnerAuthorizationEpoch, _check_epoch_path

        if type(epoch) is not OwnerAuthorizationEpoch:
            raise PermissionError(_DENIED)
        try:
            epoch_pin = _observe_owner_store(epoch._path, _check_epoch_path)
            credential_pin = _observe_owner_store(self._path, _check_credential_path)
            generation, enabled = epoch.current(subject)
            if (enabled is not True
                    or _observe_owner_store(epoch._path, _check_epoch_path) != epoch_pin
                    or _observe_owner_store(self._path, _check_credential_path) != credential_pin):
                raise PermissionError(_DENIED)
            self.verify(subject, passphrase)
            if (_observe_owner_store(epoch._path, _check_epoch_path) != epoch_pin
                    or _observe_owner_store(self._path, _check_credential_path) != credential_pin
                    or epoch.current(subject) != (generation, True)
                    or _observe_owner_store(epoch._path, _check_epoch_path) != epoch_pin
                    or _observe_owner_store(self._path, _check_credential_path) != credential_pin):
                raise PermissionError(_DENIED)
        except (OSError, ValueError, TypeError, MemoryError):
            raise PermissionError(_DENIED) from None
        return generation


def _initialize_disabled_owner(directory, subject, passphrase):
    """Offline first-enrollment primitive for trusted provisioning code only.

    Caller must independently establish owner identity and exclusive access to
    an OS-protected directory before calling. No UI or agent access. Never
    enables the role, repairs interrupted enrollment or overwrites any file.
    The epoch's exclusive creation serializes competing first enrollments.
    The two files are not an atomic transaction: failure leaves any created
    state in place for separately authorized offline recovery.
    """
    from .owner_authorization_epoch import OwnerAuthorizationEpoch, _check_epoch_path

    _inputs(subject, passphrase)
    try:
        root = Path(directory)
        if '..' in root.parts:
            raise PermissionError(_DENIED)
        root = root.absolute()
        if os.name == 'nt':
            _check_windows_fixed_storage(root)
        # Inspect from the anchor down, before following any redirected parent.
        # This is a preflight, not an ACL check or race-proof handle binding.
        for component in (*reversed(root.parents), root):
            info = component.lstat()
            if (not stat.S_ISDIR(info.st_mode)
                    or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise PermissionError(_DENIED)
        epoch_path = root / 'owner-authorization.sqlite3'
        credential_path = root / 'owner-passphrase.sqlite3'
        for path in (epoch_path, credential_path):
            for suffix in ('', '-journal', '-wal', '-shm'):
                if os.path.lexists(str(path) + suffix):
                    raise PermissionError(_DENIED)
        epoch = OwnerAuthorizationEpoch(epoch_path)
        epoch.initialize(subject)
        epoch_pin = _observe_owner_store(epoch_path, _check_epoch_path)
        OwnerPassphraseStore(credential_path).initialize(subject, passphrase)
        credential_pin = _observe_owner_store(credential_path, _check_credential_path)
        if (_observe_owner_store(epoch_path, _check_epoch_path) != epoch_pin
                or epoch.current(subject) != (1, False)
                or _observe_owner_store(epoch_path, _check_epoch_path) != epoch_pin
                or _observe_owner_store(credential_path, _check_credential_path) != credential_pin):
            raise PermissionError(_DENIED)
    except (OSError, ValueError, TypeError, MemoryError):
        raise PermissionError(_DENIED) from None
