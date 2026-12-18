"""Offline candidate for single-file, disabled-only first enrollment.

The trusted caller must independently establish owner identity, exclusive
access and OS-protected local storage. The native coordinator binds a fresh
salt and the existing passphrase policy to one precreated empty file. Existing
runtime stores and admission remain separate. No migration or role activation.
"""
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from secrets import token_bytes

from . import owner_passphrase
from .owner_authorization_epoch import (
    _SCHEMA as _EPOCH_SCHEMA, _LOGIN_SCHEMA, _bounded_owner_schema,
    _configure_owner_connection, _subject,
)
from .owner_passphrase import _SCHEMA as _PASSPHRASE_SCHEMA

_DENIED = 'OWNER_ATOMIC_ENROLLMENT_UNAVAILABLE'


def _initialize_disabled_rows(db, subject, salt, verifier, *, _native_target=None,
                              _checkpoint=None):
    """Create all three tables and disabled rows in one owned transaction.

    Only an empty, persistent main database is admitted. No attached or temp
    databases, active transaction, migration, enablement, or automatic retry.
    This is transaction atomicity, not ACL, path identity or rollback protection.
    On a commit error the caller must independently inspect the durable outcome.
    The optional private native target binds an extra precommit observation to
    the trusted wrapper's existing pin; it does not prove SQLite handle identity.
    A recoverable enrollment also checks its sealed checkpoint before commit.
    """
    started = False
    try:
        _subject(subject)
        if _checkpoint is not None and _native_target is None:
            raise PermissionError(_DENIED)
        if (type(db) is not sqlite3.Connection or db.in_transaction
                or type(salt) is not bytes or len(salt) != 32
                or type(verifier) is not bytes or len(verifier) != 32):
            raise PermissionError(_DENIED)
        databases = db.execute('PRAGMA database_list').fetchall()
        if (len(databases) != 1 or databases[0][:2] != (0, 'main')
                or not databases[0][2]):
            raise PermissionError(_DENIED)
        _configure_owner_connection(db, write=True, denied=_DENIED)
        # FULL can lose the final committed transaction after a power loss in
        # rollback-journal DELETE mode. EXTRA also requests a directory sync.
        # This connection-local setting does not prove OS/storage durability.
        db.execute('PRAGMA main.synchronous=EXTRA')
        if db.execute('PRAGMA main.synchronous').fetchone() != (3,):
            raise PermissionError(_DENIED)
        db.execute('BEGIN IMMEDIATE')
        started = True
        if (db.execute('PRAGMA main.journal_mode').fetchone()[0]
                not in ('delete', 'truncate', 'persist', 'wal')
                or db.execute('PRAGMA main.synchronous').fetchone() != (3,)
                or _bounded_owner_schema(db, limit=1)
                or db.execute('PRAGMA main.user_version').fetchone() != (0,)
                or db.execute('PRAGMA main.application_id').fetchone() != (0,)):
            raise PermissionError(_DENIED)
        for schema in (_EPOCH_SCHEMA, _LOGIN_SCHEMA, _PASSPHRASE_SCHEMA):
            db.execute(schema)
        epoch = db.execute('INSERT INTO main.owner_epoch VALUES (1, ?, 1, 0)', (subject,))
        credential = db.execute('INSERT INTO main.owner_passphrase VALUES (1, ?, ?, ?, 0)',
                                (subject, salt, verifier))
        if (epoch.rowcount != 1 or credential.rowcount != 1
                or _bounded_owner_schema(db, limit=4) != [
                    ('table', 'owner_epoch', _EPOCH_SCHEMA),
                    ('table', 'owner_login_claim', _LOGIN_SCHEMA),
                    ('table', 'owner_passphrase', _PASSPHRASE_SCHEMA)]
                or db.execute('SELECT * FROM main.owner_epoch LIMIT 2').fetchall()
                != [(1, subject, 1, 0)]
                or db.execute('SELECT * FROM main.owner_passphrase LIMIT 2').fetchall()
                != [(1, subject, salt, verifier, 0)]
                or db.execute('SELECT 1 FROM main.owner_login_claim LIMIT 1').fetchone() is not None):
            raise PermissionError(_DENIED)
        if _native_target is not None:
            path, pinned = _native_target
            if (not db.in_transaction
                    or db.execute('PRAGMA main.journal_mode').fetchone() != ('delete',)
                    or _observe_native_atomic_target(path, during_write=True) != pinned):
                raise PermissionError(_DENIED)
            if _checkpoint is not None:
                from .owner_enrollment_recovery import _require_sealed_checkpoint
                _require_sealed_checkpoint(path.parent, pinned, _checkpoint)
            _require_atomic_layout(path.parent)
        db.execute('COMMIT')
        started = False
    except (OSError, sqlite3.Error, ValueError, TypeError, MemoryError):
        raise PermissionError(_DENIED) from None
    finally:
        if started and db.in_transaction:
            try:
                db.execute('ROLLBACK')
            except sqlite3.Error:
                # Do not report success or retry when rollback itself fails.
                raise PermissionError(_DENIED) from None


def _verify_disabled_enrollment(db, subject, salt, verifier):
    """Confirm only an exact initial disabled enrollment after uncertain commit.

    Requires a fresh trusted read-only connection to independently identified,
    protected storage and the original expected inputs. Never use this as an
    authentication decision, retry signal, or proof against database rollback.
    No writes, recovery of missing credentials, or secret material returned.
    A same-connection data version comparison detects observed concurrent
    commits, not changes after the final observation or file replacement.
    """
    started = False
    try:
        _subject(subject)
        if (type(db) is not sqlite3.Connection or db.in_transaction
                or type(salt) is not bytes or len(salt) != 32
                or type(verifier) is not bytes or len(verifier) != 32):
            raise PermissionError(_DENIED)
        databases = db.execute('PRAGMA database_list').fetchall()
        if (len(databases) != 1 or databases[0][:2] != (0, 'main')
                or not databases[0][2]):
            raise PermissionError(_DENIED)
        _configure_owner_connection(db, write=False, denied=_DENIED)
        version = db.execute('PRAGMA main.data_version').fetchone()
        if (type(version) is not tuple or len(version) != 1
                or type(version[0]) is not int or version[0] < 0):
            raise PermissionError(_DENIED)
        db.execute('BEGIN')
        started = True
        if (not db.in_transaction
                or db.execute('PRAGMA main.journal_mode').fetchone()[0]
                not in ('delete', 'truncate', 'persist', 'wal')
                or db.execute('PRAGMA query_only').fetchone() != (1,)
                or db.execute('PRAGMA main.user_version').fetchone() != (0,)
                or db.execute('PRAGMA main.application_id').fetchone() != (0,)
                or _bounded_owner_schema(db, limit=4) != [
                    ('table', 'owner_epoch', _EPOCH_SCHEMA),
                    ('table', 'owner_login_claim', _LOGIN_SCHEMA),
                    ('table', 'owner_passphrase', _PASSPHRASE_SCHEMA)]
                or db.execute('SELECT slot=1 AND subject=? AND revision=1 AND enabled=0 '
                              'FROM main.owner_epoch LIMIT 2', (subject,)).fetchall() != [(1,)]
                or db.execute('SELECT slot=1 AND subject=? AND salt=? AND verifier=? AND failures=0 '
                              'FROM main.owner_passphrase LIMIT 2',
                              (subject, salt, verifier)).fetchall() != [(1,)]
                or db.execute('SELECT count(*) FROM (SELECT 1 FROM main.owner_login_claim LIMIT 1)'
                              ).fetchone() != (0,)):
            raise PermissionError(_DENIED)
        db.execute('COMMIT')
        if (db.in_transaction
                or db.execute('PRAGMA main.data_version').fetchone() != version):
            raise PermissionError(_DENIED)
        started = False
    except (OSError, sqlite3.Error, ValueError, TypeError, MemoryError):
        raise PermissionError(_DENIED) from None
    finally:
        if started and db.in_transaction:
            try:
                db.execute('ROLLBACK')
            except sqlite3.Error:
                raise PermissionError(_DENIED) from None


def _require_absent_atomic_sidecars(path, *, allow_rollback_journal=False):
    """Only confirmed absence, except a regular journal during an owned write."""
    import os
    import stat

    journal_present = False
    for suffix in ('-journal', '-wal', '-shm'):
        try:
            info = os.lstat(str(path) + suffix)
        except FileNotFoundError:
            continue
        except OSError:
            raise PermissionError(_DENIED) from None
        if (allow_rollback_journal is True and suffix == '-journal'
                and stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                and not getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            journal_present = True
            continue
        raise PermissionError(_DENIED)
    return journal_present


def _require_atomic_layout(root):
    """Reject observed legacy store names without opening or repairing them."""
    try:
        for name in ('owner-authorization.sqlite3', 'owner-passphrase.sqlite3'):
            for suffix in ('', '-journal', '-wal', '-shm'):
                try:
                    (root / (name + suffix)).lstat()
                except FileNotFoundError:
                    continue
                raise PermissionError(_DENIED)
    except (OSError, ValueError):
        raise PermissionError(_DENIED) from None


def _observe_native_atomic_target(path, *, during_write=False, require_default_owner=False):
    """Require existing strict profiles; allow a journal only in an owned write.

    A present owned journal must match the separate inherited-file profile.
    This is a descriptor observation, not effective access proof. Never change
    or delete sidecars or use this observation as continuous protection.
    """
    import stat
    from .account_vault import (_inspect_windows_storage_handle_dacl,
                                _require_windows_acl_volume,
                                _storage_descriptor_path_snapshot)
    from .owner_authorization_epoch import _check_epoch_path

    if type(require_default_owner) is not bool or (require_default_owner and during_write):
        raise PermissionError(_DENIED)
    _require_atomic_layout(path.parent)
    _check_epoch_path(path, creating=False)
    _require_windows_acl_volume(path.anchor)
    before = _storage_descriptor_path_snapshot(str(path))
    if (before[-1][-1] != stat.S_IFREG
            or before[-2][-1] != stat.S_IFDIR
            or _inspect_windows_storage_handle_dacl(
                str(path.parent), _strict_profile=True,
                **({'_require_default_owner': True} if require_default_owner else {})) is not True
            or _inspect_windows_storage_handle_dacl(str(path), _strict_profile=True) is not True):
        raise PermissionError(_DENIED)
    journal_present = _require_absent_atomic_sidecars(path, allow_rollback_journal=during_write)
    # A completed row-creation transaction in DELETE mode must have a
    # journal to inspect. An absent journal is not a successful security check.
    if during_write is True and not journal_present:
        raise PermissionError(_DENIED)
    if journal_present:
        journal = str(path) + '-journal'
        journal_pin = _storage_descriptor_path_snapshot(journal)
        if (journal_pin[:-1] != before[:-1]
                or journal_pin[-1][-1] != stat.S_IFREG
                or _inspect_windows_storage_handle_dacl(journal, _inherited_file_profile=True) is not True
                or _storage_descriptor_path_snapshot(journal) != journal_pin):
            raise PermissionError(_DENIED)
    if (_require_absent_atomic_sidecars(path, allow_rollback_journal=during_write) is not journal_present
            or _storage_descriptor_path_snapshot(str(path)) != before):
        raise PermissionError(_DENIED)
    # Presence alone is not identity: a different regular journal can replace
    # the inspected journal during the final sidecar/primary-file observation.
    if journal_present and _storage_descriptor_path_snapshot(journal) != journal_pin:
        raise PermissionError(_DENIED)
    _require_atomic_layout(path.parent)
    return before


def _initialize_precreated_native_file(directory, subject, salt, verifier, *, _expected_pin=None,
                                       _checkpoint=None):
    """Offline admission for an independently provisioned empty protected file.

    Trusted owner coordinator only. Requires exclusive access and independently
    established owner identity. Does not create files, directories or ACLs,
    migrate stores, repair failures, authenticate a user or grant authority.
    Path/ACL observations are not continuous handle binding or rollback proof.
    A denied result after commit may leave a complete disabled enrollment.
    Never automatically retry or delete the target.
    """
    db = None
    try:
        _subject(subject)
        if (type(salt) is not bytes or len(salt) != 32
                or type(verifier) is not bytes or len(verifier) != 32):
            raise PermissionError(_DENIED)
        root = Path(directory)
        if not root.is_absolute() or '..' in root.parts or root == root.parent:
            raise PermissionError(_DENIED)
        path = root / 'owner-atomic.sqlite3'
        pinned = _observe_native_atomic_target(path, require_default_owner=True)
        if ((_expected_pin is not None and pinned != _expected_pin)
                or path.lstat().st_size != 0):
            raise PermissionError(_DENIED)
        db = sqlite3.connect(path.as_uri() + '?mode=rw', uri=True,
                             isolation_level=None, timeout=2)
        if (_observe_native_atomic_target(path, require_default_owner=True) != pinned
                or db.execute('PRAGMA main.journal_mode').fetchone() != ('delete',)):
            raise PermissionError(_DENIED)
        _initialize_disabled_rows(db, subject, salt, verifier, _native_target=(path, pinned),
                                  **({'_checkpoint': _checkpoint} if _checkpoint is not None else {}))
        db.close()
        db = None
        if _observe_native_atomic_target(path) != pinned:
            raise PermissionError(_DENIED)
    except (OSError, sqlite3.Error, ValueError, TypeError, MemoryError):
        raise PermissionError(_DENIED) from None
    finally:
        if db is not None:
            try:
                db.close()
            except sqlite3.Error:
                raise PermissionError(_DENIED) from None


def _require_bounded_initial_header(path):
    """Admit only a small, complete rollback-format initial database header."""
    import os

    with path.open('rb') as stream:
        size = os.fstat(stream.fileno()).st_size
        if not 512 <= size <= 1024 * 1024:
            raise PermissionError(_DENIED)
        header = stream.read(100)
        if os.fstat(stream.fileno()).st_size != size:
            raise PermissionError(_DENIED)
    if (len(header) != 100 or header[:16] != b'SQLite format 3\x00'
            or header[18:20] != b'\x01\x01'):
        raise PermissionError(_DENIED)
    page_size = int.from_bytes(header[16:18], 'big')
    if page_size == 1:
        page_size = 65536
    pages = int.from_bytes(header[28:32], 'big')
    if (not 512 <= page_size <= 65536 or page_size & (page_size - 1)
            or not pages or pages * page_size != size
            or header[24:28] != header[92:96]):
        raise PermissionError(_DENIED)


def _reconcile_precreated_native_file(directory, subject, salt, verifier, *, _expected_pin=None):
    """Inspect exact initial disabled enrollment, never repair or authorize.

    Requires independently authenticated owner, original expected inputs and
    exclusive protected storage. Reject ambiguous or journal-dependent states;
    do not delete sidecars, create files, or retry. Observations do not prove
    continuous handle binding or rollback resistance.
    """
    db = None
    try:
        _subject(subject)
        if (type(salt) is not bytes or len(salt) != 32
                or type(verifier) is not bytes or len(verifier) != 32):
            raise PermissionError(_DENIED)
        root = Path(directory)
        if not root.is_absolute() or '..' in root.parts or root == root.parent:
            raise PermissionError(_DENIED)
        path = root / 'owner-atomic.sqlite3'
        pinned = _observe_native_atomic_target(path)
        if _expected_pin is not None and pinned != _expected_pin:
            raise PermissionError(_DENIED)
        # WAL read-only connections may still create sidecars. Reject WAL
        # header versions before SQLite opens the file. No immutable bypass.
        _require_bounded_initial_header(path)
        if _observe_native_atomic_target(path) != pinned:
            raise PermissionError(_DENIED)
        db = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True,
                             isolation_level=None, timeout=2)
        if (_observe_native_atomic_target(path) != pinned
                or db.execute('PRAGMA main.journal_mode').fetchone() != ('delete',)):
            raise PermissionError(_DENIED)
        _verify_disabled_enrollment(db, subject, salt, verifier)
        db.close()
        db = None
        if _observe_native_atomic_target(path) != pinned:
            raise PermissionError(_DENIED)
    except (OSError, sqlite3.Error, ValueError, TypeError, MemoryError):
        raise PermissionError(_DENIED) from None
    finally:
        if db is not None:
            try:
                db.close()
            except sqlite3.Error:
                raise PermissionError(_DENIED) from None


@dataclass(frozen=True, slots=True, repr=False)
class _NativeEnrollmentPlan:
    """Private pre-write observations. Never use a plan as proof of identity."""
    directory: Path
    subject: str
    pin: tuple
    salt: bytes


def _prepare_native_enrollment(directory, subject):
    """Observe a dedicated, protected empty target before collecting a phrase.

    The trusted offline caller must retain the original plan independently
    for any subsequent reconciliation. No passphrase or verifier in the plan.
    """
    try:
        _subject(subject)
        root = Path(directory)
        if not root.is_absolute() or '..' in root.parts or root == root.parent:
            raise PermissionError(_DENIED)
        path = root / 'owner-atomic.sqlite3'
        pin = _observe_native_atomic_target(path, require_default_owner=True)
        if path.lstat().st_size != 0:
            raise PermissionError(_DENIED)
        return _NativeEnrollmentPlan(root, subject, pin, token_bytes(32))
    except (OSError, ValueError, TypeError, MemoryError):
        raise PermissionError(_DENIED) from None


def _plan_verifier(plan, passphrase):
    if (type(plan) is not _NativeEnrollmentPlan or type(plan.pin) is not tuple
            or not plan.pin or type(plan.salt) is not bytes or len(plan.salt) != 32):
        raise PermissionError(_DENIED)
    return owner_passphrase._derive(owner_passphrase._inputs(plan.subject, passphrase), plan.salt)


def _review_disabled_native_owner(plan, passphrase):
    """One read-only review after an uncertain commit. Never use for login.

    The caller must independently authenticate the owner, retain the original
    plan privately and hold exclusive access to the protected storage.
    No retry, repair, credential export, activation or action authorization.
    """
    try:
        verifier = _plan_verifier(plan, passphrase)
        _reconcile_precreated_native_file(plan.directory, plan.subject, plan.salt,
                                          verifier, _expected_pin=plan.pin)
    except (OSError, sqlite3.Error, ValueError, TypeError, MemoryError):
        raise PermissionError(_DENIED) from None


def _provision_disabled_native_owner(plan, passphrase, *, _checkpoint=None):
    """Perform one offline write and confirm the initial state on a fresh reader.

    Trusted provisioning code only. A denial can follow a durable commit.
    Preserve the file and original plan for independent read-only review.
    Never retry, replace, activate, issue a login or use this for sign-in.
    """
    try:
        verifier = _plan_verifier(plan, passphrase)
        # Each wrapper must compare its first observation to the original
        # plan, including across derivation and the writer-to-reader gap.
        _initialize_precreated_native_file(plan.directory, plan.subject, plan.salt,
                                           verifier, _expected_pin=plan.pin,
                                           **({'_checkpoint': _checkpoint} if _checkpoint is not None else {}))
        _reconcile_precreated_native_file(plan.directory, plan.subject, plan.salt,
                                          verifier, _expected_pin=plan.pin)
    except (OSError, sqlite3.Error, ValueError, TypeError, MemoryError):
        raise PermissionError(_DENIED) from None
