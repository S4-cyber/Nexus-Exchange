"""Owner-consented, one-shot Diplomat mailbox status probe; never dispatches."""
from dataclasses import dataclass, field
from math import isfinite
from time import monotonic

from .account_vault import _validate_zoho
from .zoho_refresh import AccessGrant, renew_access
from .zoho_read import MAX_LIMIT, MailPage, read_page


@dataclass(frozen=True, slots=True)
class MailboxStatus:
    count: int
    requests: int = field(default=3, init=False)
    mailbox_complete: bool = field(default=False, init=False)
    external_authority: bool = field(default=False, init=False)
    dispatch_enabled: bool = field(default=False, init=False)
    independently_verified: bool = field(default=False, init=False)


def probe_mailbox(vault, *, expected_email, approved=None, halt_check=None, limit=10):
    """Use one selected DPAPI record, one renewal and at most one mail page.

    Trusted local caller must obtain fresh consent for the selected mailbox and
    serialize account mutations. Check record equality at adapter checkpoints;
    not an atomic lock or provider revocation. Clock checks bound admission,
    not wall-clock duration of a blocking request. Never persist access grants,
    identifiers or message contents. No retry, polling or dispatch authority.
    """
    def active():
        try:
            return approved is True and halt_check() is False
        except Exception:
            return False

    if not active():
        raise PermissionError('ZOHO_SESSION_NOT_AUTHORIZED')
    if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
        raise ValueError('ZOHO_SESSION_INVALID_LIMIT')
    if type(expected_email) is not str or not 1 <= len(expected_email) <= 254:
        raise ValueError('ZOHO_SESSION_INVALID_MAILBOX')
    start = monotonic()
    previous = start
    budget = 60
    try:
        record = _validate_zoho(vault.load('zoho')).copy()
    except (OSError, ValueError, TypeError):
        raise ValueError('ZOHO_SESSION_RECORD_UNAVAILABLE') from None
    if record['email'] != expected_email:
        raise ValueError('ZOHO_SESSION_MAILBOX_MISMATCH')

    denied = False

    def stopped():
        nonlocal previous, denied
        if denied:
            return True
        try:
            if active() and _validate_zoho(vault.load('zoho')) == record and active():
                now = monotonic()
                if isfinite(now) and isfinite(start) and previous <= now and now - start < budget:
                    previous = now
                    return False
        except Exception:
            pass
        denied = True
        return True

    def require_current():
        if stopped():
            raise PermissionError('ZOHO_SESSION_SCOPE_EXPIRED_OR_HALTED')

    require_current()
    try:
        grant = renew_access(client_id=record['client_id'], client_secret=record['client_secret'],
                             refresh_token=record['refresh_token'], approved=True, halt_check=stopped)
    except PermissionError:
        raise PermissionError('ZOHO_SESSION_RENEWAL_DENIED') from None
    except (OSError, ValueError):
        raise ValueError('ZOHO_SESSION_RENEWAL_FAILED') from None
    if (type(grant) is not AccessGrant or type(grant.expires_in) is not int or
            not 1 <= grant.expires_in <= 3600 or grant.external_authority is not False):
        raise ValueError('ZOHO_SESSION_INVALID_GRANT')
    # Renewal request start predates token issuance, so use it conservatively.
    budget = min(budget, grant.expires_in)
    require_current()
    try:
        page = read_page(expected_email, grant.access_token, approved=True,
                         halt_check=stopped, limit=limit)
    except PermissionError:
        raise PermissionError('ZOHO_SESSION_READ_DENIED') from None
    except (OSError, ValueError):
        raise ValueError('ZOHO_SESSION_READ_FAILED') from None
    require_current()
    if (type(page) is not MailPage or type(page.count) is not int or
            not 0 <= page.count <= limit or type(page.message_refs) is not tuple or
            len(page.message_refs) != page.count or page.requests != 2 or
            any(flag is not False for flag in (page.external_authority, page.dispatch_enabled,
                                                page.mailbox_complete, page.independently_verified))):
        raise ValueError('ZOHO_SESSION_INVALID_PAGE')
    return MailboxStatus(page.count)
