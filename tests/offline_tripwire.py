"""Test-only Python networking tripwire; not an operating-system sandbox."""
import socket
import ssl
from contextlib import ExitStack, contextmanager
from unittest.mock import patch


@contextmanager
def forbid_python_network():
    """Fail on common DNS, socket and TLS I/O, even if the caller catches it.

    Use only in isolated, synchronous tests. Native code and child processes
    are not isolated by this check; no production runtime policy is changed.
    """
    attempted = False

    def blocked(*args, **kwargs):
        nonlocal attempted
        attempted = True
        raise AssertionError("unexpected Python network attempt")

    with ExitStack() as stack:
        for owner, names in (
            (socket, ("getaddrinfo", "gethostbyname", "gethostbyname_ex", "gethostbyaddr",
                      "getnameinfo", "create_connection")),
            (socket.socket, ("connect", "connect_ex", "send", "sendall", "sendto", "sendmsg")),
            (ssl.SSLSocket, ("connect", "connect_ex", "send", "sendall", "write", "do_handshake")),
        ):
            for name in names:
                if hasattr(owner, name):
                    stack.enter_context(patch.object(owner, name, blocked))
        try:
            yield
        finally:
            if attempted:
                raise AssertionError("unexpected Python network attempt during offline acceptance")
