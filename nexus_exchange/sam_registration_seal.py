"""Fresh-only authenticated SAM accounting ledger candidate; no dispatch.

Assumes a trusted owner-controlled directory, process, and clock. A seal detects
changes without the protected key, not rollback of a previously valid database.
Never reset, migrate, or recreate a missing member of an existing pair here.
"""
from contextlib import contextmanager
from hashlib import sha256
import hmac
import json
import stat

from .sam_registration_binding import BoundRegistrationBudget, _SCHEMA, _DIGEST
from .sam_registration_budget import COOLDOWN, MAX_ROWS, WINDOW, _stamp
from .sam_registration_key import RegistrationKeyVault, _exists
from .sam_registration_preflight import (check_scope_history, check_consent_scope_history,
                                         check_consent_reservation_readiness)

_SEAL_SCHEMA = 'CREATE TABLE ledger_seal (id INTEGER PRIMARY KEY, mac TEXT NOT NULL)'
_DOMAIN = b'nexus.sam-registration-ledger.v1\0'


def _seal(secret, rows):
    if type(secret) is not bytes or len(secret) != 32:
        raise ValueError('SAM_SEAL_KEY_INVALID')
    payload = json.dumps(rows, ensure_ascii=True, separators=(',', ':'), allow_nan=False).encode('ascii')
    return hmac.new(secret, _DOMAIN + payload, sha256).hexdigest()


class SealedRegistrationBudget(BoundRegistrationBudget):
    """Authenticate all validated rows before mutation and reseal on commit.

    Initialization creates a new key before creating the sole canonical ledger.
    If either operation fails, preserve any artifacts for manual review. This
    intentionally does not accept an existing standalone key or legacy ledger.
    """
    def __init__(self, directory):
        self._vault = RegistrationKeyVault(directory)
        super().__init__(self._vault.ledger_path)

    def initialize(self, *, approved=None):
        if approved is not True:
            raise PermissionError('SAM_SEAL_CONSENT_REQUIRED')
        if _exists(self.path):
            raise FileExistsError('SAM_SEAL_LEDGER_EXISTS')
        self._vault.initialize(approved=True)
        # Verify unlock before creating the ledger; no retry or deletion on error.
        _seal(self._vault.load(), [])
        super().initialize()

    def _check_file(self):
        super()._check_file()
        if getattr(self.path.lstat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError('SAM_SEAL_FILE_INVALID')

    @staticmethod
    def _check_schema(db):
        rows = db.execute('SELECT type,name,tbl_name,sql FROM main.sqlite_master '
                          'ORDER BY name LIMIT 3').fetchall()
        if rows != [('table', 'ledger_seal', 'ledger_seal', _SEAL_SCHEMA),
                    ('table', 'reservations', 'reservations', _SCHEMA)]:
            raise ValueError('SAM_SEAL_SCHEMA_INVALID')

    @contextmanager
    def _transaction(self, *, initial=False):
        with self._authenticated_transaction(initial=initial) as (db, _):
            yield db

    @contextmanager
    def _authenticated_transaction(self, *, initial=False):
        secret = self._vault.load()
        with super()._transaction(initial=initial) as db:
            if initial:
                yield db, secret
                db.execute(_SEAL_SCHEMA)
                db.execute('INSERT INTO main.ledger_seal VALUES (1,?)',
                           (_seal(secret, self._history(db)),))
                return
            rows = db.execute('SELECT id,mac FROM main.ledger_seal LIMIT 2').fetchall()
            if (len(rows) != 1 or rows[0][0] != 1 or type(rows[0][1]) is not str
                    or not _DIGEST.fullmatch(rows[0][1])):
                raise ValueError('SAM_SEAL_RECORD_INVALID')
            if not hmac.compare_digest(rows[0][1], _seal(secret, self._history(db))):
                raise ValueError('SAM_SEAL_MISMATCH')
            yield db, secret
            updated = _seal(secret, self._history(db))
            if not hmac.compare_digest(rows[0][1], updated):
                db.execute('UPDATE main.ledger_seal SET mac=? WHERE id=1', (updated,))

    def preview_scope(self, uei, api_key):
        """Derive scope with the same key that authenticates existing history.

        No provisioning, reservation, migration or external authority. Block
        known recovery sidecars; trusted directory assumption still applies.
        Only empty or entirely matching retryable history is supported.
        """
        return self._preview_scope(uei, api_key, for_consent=False)

    def preview_consent_scope(self, uei, api_key):
        """Read-only consent binding includes the exact sealed retry history.

        The returned binding is deliberately not a reservation request binding.
        """
        return self._preview_scope(uei, api_key, for_consent=True)

    def _require_no_recovery_sidecars(self):
        if any(_exists(self.path.with_name(self.path.name + suffix))
               for suffix in ('-journal', '-wal', '-shm')):
            raise PermissionError('SAM_SCOPE_HISTORY_REVIEW_REQUIRED')

    def preview_reservation_readiness(self, uei, api_key, *, expected_binding, now):
        """Read-only observation, not consent, quota, reservation or dispatch.

        Checks the sealed history and the same pacing predicate as reserve
        under one transaction. No admission is carried into a later call.
        """
        self._require_no_recovery_sidecars()
        with self._authenticated_transaction() as (db, secret):
            return check_consent_reservation_readiness(
                secret, uei, api_key, self._history(db),
                expected_binding=expected_binding, now=now)

    def _preview_scope(self, uei, api_key, *, for_consent):
        self._require_no_recovery_sidecars()
        with self._authenticated_transaction() as (db, secret):
            checker = check_consent_scope_history if for_consent else check_scope_history
            return checker(secret, uei, api_key, self._history(db))

    def inspect(self, now):
        """Return redacted authenticated accounting at an explicit UTC instant.

        Uses the same locked transaction and integrity checks as mutation, but
        writes no logical records or new seal. This is a local observation, not
        verified provider quota, dispatch permission, worker exit or recovery.
        An expired unclaimed reservation remains open until trusted completion.
        """
        stamp = _stamp(now)
        with self._transaction() as db:
            rows = self._history(db)
            state = 'NONE'
            cooldown = 0
            if rows:
                last = rows[-1]
                latest = max(value for value in (last[2], last[3], last[7]) if value is not None)
                if stamp < latest:
                    raise ValueError('SAM_SEAL_CLOCK_BEFORE_HISTORY')
                if last[3] is None:
                    state = 'RESERVED' if last[7] is None else 'CLAIMED'
                    cooldown = None
                else:
                    cooldown = max(0, COOLDOWN - (stamp - last[3]))
            return {
                'as_of_utc_seconds': stamp,
                'reservation_count': len(rows),
                'rolling_24h_count': sum(stamp - row[2] < WINDOW for row in rows),
                'remaining_history_capacity': MAX_ROWS - len(rows),
                'open_state': state,
                'cooldown_seconds': cooldown,
                'external_authority': False,
            }
