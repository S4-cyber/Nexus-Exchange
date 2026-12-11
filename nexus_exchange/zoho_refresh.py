"""Explicit one-shot US Zoho Self Client token renewal, not a dispatch grant.

No token cache, background renewal, scope expansion, redirect, retry or storage.
The trusted local caller owns consent, credential selection and token lifetime.
"""
from dataclasses import dataclass, field
import http.client
import json
import re
from urllib.parse import urlencode

HOST = 'accounts.zoho.com'
MAX_BYTES = 16384
_TOKEN = re.compile(r'[A-Za-z0-9._~-]{1,4096}')


@dataclass(frozen=True, slots=True)
class AccessGrant:
    access_token: str = field(repr=False)
    expires_in: int
    external_authority: bool = field(default=False, init=False)


def _permit(approved, halt_check):
    if approved is not True:
        raise PermissionError('ZOHO_REFRESH_CONSENT_REQUIRED')
    try:
        active = halt_check() is False
    except Exception:
        active = False
    if not active:
        raise PermissionError('ZOHO_REFRESH_HALTED_OR_UNKNOWN')


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate key')
        result[key] = value
    return result


def _constant(_value):
    raise ValueError('invalid constant')


def _decode(raw):
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_BYTES:
        raise ValueError('ZOHO_REFRESH_RESPONSE_SIZE')
    try:
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=_pairs,
                          parse_constant=_constant)
    except (ValueError, RecursionError):
        raise ValueError('ZOHO_REFRESH_INVALID_JSON') from None
    if (type(data) is not dict or 'error' in data or 'refresh_token' in data or
            data.get('api_domain') not in ('https://www.zohoapis.com', 'https://api.zoho.com') or
            type(data.get('token_type')) is not str or data['token_type'].lower() != 'bearer' or
            type(data.get('expires_in')) is not int or not 1 <= data['expires_in'] <= 3600 or
            type(data.get('access_token')) is not str or not _TOKEN.fullmatch(data['access_token'])):
        raise ValueError('ZOHO_REFRESH_INVALID_GRANT')
    return AccessGrant(data['access_token'], data['expires_in'])


def renew_access(*, client_id, client_secret, refresh_token, approved=None, halt_check=None):
    """Return a transient credential from at most one fixed TLS form POST.

    The returned lifetime is provider-reported, not an absolute expiration or
    proof of scope. Do not log/serialize the grant or use it for sending.
    A transmitted request cannot be undone; socket timeout is not a total deadline.
    """
    _permit(approved, halt_check)
    if any(type(value) is not str or not _TOKEN.fullmatch(value)
           for value in (client_id, client_secret, refresh_token)):
        raise ValueError('ZOHO_REFRESH_INVALID_CREDENTIAL')
    body = urlencode(dict(client_id=client_id, client_secret=client_secret,
                          refresh_token=refresh_token, grant_type='refresh_token'))
    try:
        conn = http.client.HTTPSConnection(HOST, timeout=12)
    except (OSError, http.client.HTTPException):
        raise ValueError('ZOHO_REFRESH_TRANSPORT_FAILED') from None
    try:
        _permit(approved, halt_check)
        # Establish TLS before sending credentials; revalidate consent after
        # DNS/TCP/TLS setup and forbid implicit reconnection on request().
        try:
            conn.connect()
        except (OSError, http.client.HTTPException):
            raise ValueError('ZOHO_REFRESH_TRANSPORT_FAILED') from None
        conn.auto_open = 0
        _permit(approved, halt_check)
        try:
            conn.request('POST', '/oauth/v2/token', body=body, headers={
                'Content-Type': 'application/x-www-form-urlencoded',
                'Accept': 'application/json', 'Accept-Encoding': 'identity'})
            response = conn.getresponse()
            if type(response.status) is not int or response.status != 200:
                raise ValueError('ZOHO_REFRESH_HTTP_REJECTED')
            raw = response.read(MAX_BYTES + 1)
        except (OSError, http.client.HTTPException):
            raise ValueError('ZOHO_REFRESH_TRANSPORT_FAILED') from None
    finally:
        try:
            conn.close()
        except (OSError, http.client.HTTPException):
            raise ValueError('ZOHO_REFRESH_CLOSE_FAILED') from None
    _permit(approved, halt_check)
    grant = _decode(raw)
    _permit(approved, halt_check)
    return grant
