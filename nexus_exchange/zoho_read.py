"""Two-request, read-only Zoho Mail US account/page probe.

Trusted owner-side callers supply the selected mailbox, ephemeral access token,
explicit consent and current halt callback. No refresh, send, body/attachment
fetch, persistence, HTML rendering or instructions are implemented here.
A provider response is not independent evidence of sender identity or authority.
"""
from dataclasses import dataclass, field
import http.client
import json
import re

HOST = 'mail.zoho.com'
MAX_BYTES = 256 * 1024
MAX_LIMIT = 25
_TIMEOUT = 12
_ID = re.compile(r'[1-9][0-9]{0,18}')
_EMAIL = re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+')
_TOKEN = re.compile(r'[A-Za-z0-9._~-]{1,4096}')


@dataclass(frozen=True, slots=True)
class MailPage:
    """Transient owner-side projection; identifiers are not for logs or agents."""
    account_id: str = field(repr=False)
    message_refs: tuple[tuple[str, str], ...] = field(repr=False)
    count: int
    requests: int = field(default=2, init=False)
    mailbox_complete: bool = field(default=False, init=False)
    external_authority: bool = field(default=False, init=False)
    dispatch_enabled: bool = field(default=False, init=False)
    independently_verified: bool = field(default=False, init=False)


def _permit(approved, halt_check):
    if approved is not True:
        raise PermissionError('ZOHO_READ_CONSENT_REQUIRED')
    try:
        active = halt_check() is False
    except Exception:
        active = False
    if not active:
        raise PermissionError('ZOHO_HALTED_OR_UNKNOWN')


def _identifier(value):
    if type(value) is int and 0 < value < 10**19:
        value = str(value)
    if type(value) is not str or not _ID.fullmatch(value):
        raise ValueError('ZOHO_INVALID_IDENTIFIER')
    return value


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('ZOHO_DUPLICATE_JSON_KEY')
        result[key] = value
    return result


def _nonstandard(_value):
    raise ValueError('ZOHO_INVALID_JSON_CONSTANT')


def _rows(raw, maximum):
    if type(raw) is not bytes or not 1 <= len(raw) <= MAX_BYTES:
        raise ValueError('ZOHO_RESPONSE_SIZE')
    try:
        payload = json.loads(raw.decode('utf-8'), object_pairs_hook=_pairs,
                             parse_constant=_nonstandard)
    except (ValueError, UnicodeError, RecursionError):
        raise ValueError('ZOHO_INVALID_JSON') from None
    if type(payload) is not dict or type(payload.get('status')) is not dict:
        raise ValueError('ZOHO_INVALID_RESPONSE')
    code = payload['status'].get('code')
    if type(code) is not int or code != 200:
        raise ValueError('ZOHO_PROVIDER_REJECTED')
    rows = payload.get('data')
    if (type(rows) is not list or len(rows) > maximum or
            any(type(row) is not dict for row in rows)):
        raise ValueError('ZOHO_INVALID_ROWS')
    return rows


def _get(path, token, approved, halt_check):
    # The transport itself admits only the two read-only route shapes, never
    # a provider URL, Location header, redirect or link from a message.
    _permit(approved, halt_check)
    if (type(path) is not str or (path != '/api/accounts' and not re.fullmatch(
            r'/api/accounts/[1-9][0-9]{0,18}/messages/view\?limit=(?:[1-9]|1[0-9]|2[0-5])', path))):
        raise ValueError('ZOHO_INVALID_READ_PATH')
    if type(token) is not str or not _TOKEN.fullmatch(token):
        raise ValueError('ZOHO_INVALID_ACCESS_TOKEN')
    try:
        conn = http.client.HTTPSConnection(HOST, timeout=_TIMEOUT)
    except (OSError, http.client.HTTPException):
        raise ValueError('ZOHO_TRANSPORT_FAILED') from None
    try:
        _permit(approved, halt_check)
        # Establish TLS before sending credentials; revalidate consent after
        # DNS/TCP/TLS setup and forbid implicit reconnection on request().
        try:
            conn.connect()
        except (OSError, http.client.HTTPException):
            raise ValueError('ZOHO_TRANSPORT_FAILED') from None
        conn.auto_open = 0
        _permit(approved, halt_check)
        try:
            conn.request('GET', path, headers={'Authorization': 'Zoho-oauthtoken ' + token,
                                              'Accept': 'application/json',
                                              'Accept-Encoding': 'identity'})
            response = conn.getresponse()
            status = response.status
            if type(status) is not int or not 100 <= status <= 599:
                raise ValueError('ZOHO_INVALID_HTTP_STATUS')
            if status != 200:
                raise ValueError('ZOHO_HTTP_' + str(status))
            raw = response.read(MAX_BYTES+1)
        except (OSError, http.client.HTTPException):
            raise ValueError('ZOHO_TRANSPORT_FAILED') from None
    finally:
        try:
            conn.close()
        except (OSError, http.client.HTTPException):
            raise ValueError('ZOHO_TRANSPORT_CLOSE_FAILED') from None
    _permit(approved, halt_check)
    return raw


def read_page(expected_email, access_token, *, approved=None, halt_check=None, limit=10):
    """Read exactly one selected account and at most one message-list page.

    The two HTTPS GETs use socket timeouts and a byte/row cap, not an OS sandbox
    or a hard wall-clock deadline. A transmitted request cannot be undone by
    later halt. No automatic retries. Callers must supply a fresh access token.
    Only numeric references are returned, never message text or credentials.
    """
    _permit(approved, halt_check)
    if (type(expected_email) is not str or len(expected_email) > 254 or
            not _EMAIL.fullmatch(expected_email)):
        raise ValueError('ZOHO_INVALID_MAILBOX')
    if type(access_token) is not str or not _TOKEN.fullmatch(access_token):
        raise ValueError('ZOHO_INVALID_ACCESS_TOKEN')
    if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
        raise ValueError('ZOHO_INVALID_PAGE_LIMIT')
    accounts = _rows(_get('/api/accounts', access_token, approved, halt_check), 32)
    ids = [_identifier(row.get('accountId')) for row in accounts]
    if len(set(ids)) != len(ids):
        raise ValueError('ZOHO_AMBIGUOUS_ACCOUNT')
    matches = [row for row in accounts if row.get('primaryEmailAddress') == expected_email]
    if len(matches) != 1:
        raise ValueError('ZOHO_SELECTED_MAILBOX_NOT_FOUND')
    selected = matches[0]
    if (selected.get('type') != 'ZOHO_ACCOUNT' or selected.get('enabled') is not True or
            selected.get('incomingBlocked') is not False or
            selected.get('mailboxStatus', 'enabled') != 'enabled'):
        raise ValueError('ZOHO_MAILBOX_UNAVAILABLE')
    account_id = _identifier(selected['accountId'])
    path = '/api/accounts/' + account_id + '/messages/view?limit=' + str(limit)
    rows = _rows(_get(path, access_token, approved, halt_check), limit)
    refs = tuple((_identifier(row.get('folderId')), _identifier(row.get('messageId')))
                 for row in rows)
    if len({message for _, message in refs}) != len(refs):
        raise ValueError('ZOHO_DUPLICATE_MESSAGE')
    _permit(approved, halt_check)
    return MailPage(account_id, refs, len(refs))
