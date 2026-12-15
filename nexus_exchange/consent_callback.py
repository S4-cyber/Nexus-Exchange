"""A single local callback for provider consent, with no request logging."""
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, HTTPServer
import re
from socket import SHUT_RDWR
from threading import Lock, Timer
from time import monotonic
from urllib.parse import parse_qs, urlsplit
from .account_providers import REDIRECT

_REQUEST_LIMIT_SECONDS = 2.0
_SESSION_LIMIT_SECONDS = 180.0


def _callback_result(target, hosts, expected):
    """Reject ambiguous, malformed or non-loopback responses without retaining them."""
    if (hosts != ['127.0.0.1:54381'] or len(target) > 16384
            or not target.startswith('/callback?') or '#' in target
            or not re.fullmatch(r'[!-~]+', target)
            or re.search(r'%(?![0-9a-fA-F]{2})', target)):
        return None
    try:
        params = parse_qs(urlsplit(target).query, keep_blank_values=True,
                         strict_parsing=True, encoding='ascii', errors='strict',
                         max_num_fields=12)
    except ValueError:
        return None
    if any(len(values) != 1 for values in params.values()):
        return None
    state = params.get('state', [''])[0]
    if not state or not state.isascii() or not compare_digest(state, expected):
        return None
    if ('code' in params) == ('error' in params):
        return None
    if 'code' in params:
        code = params['code'][0]
        return ('code', code) if re.fullmatch(r'[!-~]{1,4095}', code) else None
    error = params['error'][0]
    return ('denied', None) if re.fullmatch(r'[!-~]{1,256}', error) else None


def listener(expected):
    if type(expected) is not str or not re.fullmatch(r'[!-~]{1,256}', expected):
        raise ValueError('Invalid local consent state.')

    class Handler(BaseHTTPRequestHandler):
        def __init__(self, request, client_address, server):
            # An idle socket timeout alone cannot bound a slowly trickling request.
            self.deadline = min(monotonic() + _REQUEST_LIMIT_SECONDS,
                                server.session_deadline)

            def interrupt():
                try:
                    request.shutdown(SHUT_RDWR)
                except OSError:
                    pass

            watchdog = Timer(_REQUEST_LIMIT_SECONDS, interrupt)
            watchdog.daemon = True
            watchdog.start()
            try:
                super().__init__(request, client_address, server)
            finally:
                watchdog.cancel()
                watchdog.join()

        def setup(self):
            self.request.settimeout(0.6)
            super().setup()

        def log_message(self, *args):
            pass

        def do_GET(self):
            result = None
            # BaseHTTPRequestHandler can normalize a leading double slash.
            # Require the original request target to match the parsed path.
            words = self.requestline.split()
            if (len(words) == 3 and words[1] == self.path
                    and not (self.server.code or self.server.denied or self.server.delivered)):
                result = _callback_result(self.path, self.headers.get_all('Host'), expected)
            if result is not None and monotonic() >= self.deadline:
                result = None
            if result is not None:
                kind, code = result
                if kind == 'code':
                    self.server.code = code
                else:
                    self.server.denied = True
            self.send_response(200 if result is not None else 400)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"Return to Nexus Exchange to see your connection status.")
    class Callback(HTTPServer):
        allow_reuse_address = False
        def handle_error(self, request, client_address):
            pass
    uri = urlsplit(REDIRECT)
    server = Callback((uri.hostname, uri.port), Handler)
    server.session_deadline = monotonic() + _SESSION_LIMIT_SECONDS
    server.timeout = 0.25
    server.receive_lock = Lock()
    server.code, server.denied, server.delivered = None, False, False
    return server


def receive(server, stopped):
    # A rejected concurrent or reentrant call must not clear the active receipt.
    if not server.receive_lock.acquire(blocking=False):
        raise ValueError("Consent reception is already active.")
    try:
        if server.delivered:
            raise ValueError("Consent was cancelled or timed out.")
        try:
            # A delayed consumer cannot restart the original consent lifetime.
            while not stopped() and not server.denied:
                remaining = server.session_deadline - monotonic()
                if remaining <= 0:
                    break
                if server.code:
                    return server.code
                server.timeout = min(0.25, remaining)
                server.handle_request()
            raise ValueError("Consent was cancelled or timed out.")
        finally:
            # A successful, denied, expired or cancelled receive is terminal.
            server.code = None
            server.delivered = True
    finally:
        server.receive_lock.release()
