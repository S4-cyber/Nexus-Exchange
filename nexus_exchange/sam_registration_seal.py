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
from .sam_registration_key import RegistrationKeyVault, _exists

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
        secret = self._vault.load()
        with super()._transaction(initial=initial) as db:
            if initial:
                yield db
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
            yield db
            db.execute('UPDATE main.ledger_seal SET mac=? WHERE id=1',
                       (_seal(secret, self._history(db)),))
