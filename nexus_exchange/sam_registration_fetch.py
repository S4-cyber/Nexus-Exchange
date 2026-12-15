"""Unwired, owner-consented one-request SAM v3 registration research adapter.

Only a trusted caller may confirm the public-only key role, available quota,
exact entity and consent. These assertions do not authenticate those facts.
No background polling, retry, persistence, or commercial authority. The caller
must not log request targets, audit-hook arguments, or exception locals.
"""
from datetime import datetime, timedelta, timezone
import http.client
import re
import ssl
from urllib.parse import urlencode
from .sam_registration_response import inspect_response, _MAX_RESPONSE


class RegistrationFetchError(RuntimeError):
    """Sanitized failure, never a request URL, raw response or credential."""


class _Denied(PermissionError):
    pass


def fetch_registration(uei, api_key, *, approved=None, public_key_confirmed=None,
                       quota_confirmed=None, halt_check=None, clock=None):
    """Fetch exactly one registration section after explicit trusted consent.

    A single call budget is not a durable or daily quota. Socket timeout is
    per blocking operation, not a hard wall-time bound. No concurrent caller
    or agent may use this adapter until runtime admission is implemented.
    """
    def guard():
        try:
            halted = halt_check() if callable(halt_check) else None
        except Exception:
            raise _Denied('SAM_REGISTRATION_HALT_UNKNOWN') from None
        if (approved is not True or public_key_confirmed is not True
                or quota_confirmed is not True or halted is not False):
            raise _Denied('SAM_REGISTRATION_READ_NOT_ADMITTED')

    guard()
    if (type(uei) is not str or not re.fullmatch(r'[A-Z0-9]{12}', uei)
            or type(api_key) is not str or not re.fullmatch(r'[A-Za-z0-9_-]{8,256}', api_key)
            or api_key in uei):
        raise ValueError('Invalid registration query identity or key format.')
    clock = clock if clock is not None else lambda: datetime.now(timezone.utc)

    def stamp():
        try:
            value = clock()
        except Exception:
            raise ValueError('Invalid registration clock.') from None
        if type(value) is not datetime or value.tzinfo is not timezone.utc:
            raise ValueError('Invalid registration clock.')
        return value

    started = stamp()
    target = '/entity-information/v3/entities?' + urlencode(dict(
        ueiSAM=uei, api_key=api_key, samRegistered='Yes', includeSections='entityRegistration'))
    try:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_default_certs()
        conn = http.client.HTTPSConnection('api.sam.gov', 443, timeout=10, context=context)
        try:
            conn.set_debuglevel(0)
            guard()
            conn.request('GET', target, headers={'Accept': 'application/json',
                'Accept-Encoding': 'identity', 'User-Agent': 'NexusExchange-Preview/1'})
            response = conn.getresponse()
            guard()
            if response.status != 200:
                raise RegistrationFetchError('SAM_REGISTRATION_HTTP_STOP')
            kind = response.getheader('Content-Type')
            encoding = response.getheader('Content-Encoding')
            if (type(kind) is not str or kind.split(';', 1)[0].strip().lower() != 'application/json'
                    or encoding not in (None, 'identity')):
                raise RegistrationFetchError('SAM_REGISTRATION_CONTENT_TYPE')
            raw = response.read(_MAX_RESPONSE + 1)
        finally:
            conn.close()
        guard()
        observed = stamp()
        if not timedelta(0) <= observed - started <= timedelta(seconds=30):
            raise RegistrationFetchError('SAM_REGISTRATION_CLOCK_OR_DURATION')
        if type(raw) is not bytes or not 0 < len(raw) <= _MAX_RESPONSE or api_key.encode('ascii') in raw:
            raise RegistrationFetchError('SAM_REGISTRATION_INVALID_BODY')
        report = inspect_response(raw, expected_uei=uei, observed_at=observed, now=observed, halted=False)
        guard()
    except _Denied:
        raise _Denied('SAM_REGISTRATION_READ_NOT_ADMITTED') from None
    except Exception:
        raise RegistrationFetchError('SAM_REGISTRATION_FETCH_UNRESOLVED') from None
    return dict(report, requests=1, transport_schema='sam-v3-fixed-origin-get-v1')
