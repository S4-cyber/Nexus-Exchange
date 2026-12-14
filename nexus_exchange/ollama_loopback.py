"""Explicit, read-only IPv4 loopback inventory connector; not an inference worker.

Not wired into the desktop or runtime. No DNS, proxy, redirect, endpoint
selection, retries or remote authority. A local peer is not authenticated and
client close is not proof of server drain. The caller must own the operation.
"""
import socket

from .advisory_fixture_transcript import FIXTURE_MODEL_SHA256
from .ollama_advisory_wire import _validate_inventory_pin
from .ollama_connected_inventory import _remaining, inspect_connected_inventory


def inspect_loopback_inventory(*, expected_model, expected_sha256, deadline_ns,
                               halt_check, approved=None):
    """Open one fixed TCP connection after explicit consent and preflight.

    Uses the caller's existing monotonic deadline (at most five seconds) and
    one bounded connect attempt. The connected inspector owns its stream;
    the outer context also closes on pre-handoff and exceptional outcomes.
    This function returns untrusted captured inventory, never action authority.
    """
    if approved is not True:
        raise PermissionError('inventory consent required')
    _validate_inventory_pin(expected_model, expected_sha256)
    if expected_sha256 == FIXTURE_MODEL_SHA256:
        raise ValueError('fixture model cannot be used for Ollama')
    _remaining(deadline_ns, halt_check)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP) as stream:
            stream.settimeout(_remaining(deadline_ns, halt_check))
            _remaining(deadline_ns, halt_check)
            stream.connect(('127.0.0.1', 11434))
            _remaining(deadline_ns, halt_check)
            raw = inspect_connected_inventory(
                stream, expected_model=expected_model, expected_sha256=expected_sha256,
                deadline_ns=deadline_ns, halt_check=halt_check, approved=approved)
    except PermissionError:
        raise
    except OSError:
        raise ValueError('inventory loopback operation failed') from None
    _remaining(deadline_ns, halt_check)
    return raw
