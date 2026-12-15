"""Synthetic SAM parser lifecycle diagnostic; not a network worker or sandbox.

Only fixed built-in cases execute. No real identities, keys, ledger tokens,
provider calls, retries or runtime authority. Parent observes direct-child
exit; it does not prove process-tree containment or survive a parent crash.
"""
from datetime import datetime, timezone
from hashlib import sha256
import json
import multiprocessing
import os
from time import monotonic_ns

from .sam_registration_response import inspect_response

MAX_PARENT_MS = 15000
DEFAULT_PARENT_MS = 12000
_NS_PER_MS = 1_000_000
_FLAGS = ('network_enabled', 'dispatch_enabled', 'external_authority',
          'issuer_authenticated', 'independently_verified')


class FixtureDenied(PermissionError):
    """Fixed reason code, never child output or exception details."""


def _expected():
    # Fixed synthetic dates keep the diagnostic reproducible across years.
    now = datetime(2026, 12, 5, tzinfo=timezone.utc)
    uei = 'ABCDEF123456'
    reports = []
    for exclusion, status, holds in (
        ('N', 'REPORTED_ACTIVE_ALL_AWARDS', []),
        ('Y', 'REVIEW_REQUIRED', ['EXCLUSION_REVIEW_REQUIRED']),
    ):
        row = dict(ueiSAM=uei, samRegistered='Yes', registrationStatus='Active',
                   publicDisplayFlag='Y', exclusionStatusFlag=exclusion,
                   ueiStatus='Active', purposeOfRegistrationCode='Z2',
                   registrationExpirationDate='2027-01-01', activationDate='2026-01-01')
        raw = json.dumps(dict(totalRecords=1, entityData=[dict(entityRegistration=row)]),
                         sort_keys=True, separators=(',', ':')).encode('ascii')
        report = inspect_response(raw, expected_uei=uei, observed_at=now, now=now, halted=False)
        if (report['status'] != status or report['holds'] != holds
                or report['issuer_authenticated'] is not False
                or report['external_authority'] is not False
                or report['response_sha256'] != sha256(raw).hexdigest()):
            raise ValueError('FIXTURE_EXPECTATION_FAILED')
        reports.append(report)
    encoded = json.dumps(reports, sort_keys=True, separators=(',', ':'),
                         ensure_ascii=True, allow_nan=False).encode('ascii')
    return sha256(encoded).hexdigest().encode('ascii')


def _worker(slot):
    try:
        slot[:] = _expected()
    except Exception:
        raise SystemExit(1) from None


def _check_halt(check):
    try:
        allowed = check() is False
    except Exception:
        allowed = False
    if not allowed:
        raise FixtureDenied('HALTED_OR_UNKNOWN')


def _remaining(start, deadline):
    now = monotonic_ns()
    if not start <= now < deadline:
        raise FixtureDenied('WORKER_DEADLINE')
    return (deadline - now) / 1_000_000_000


def _cleanup(process):
    try:
        if process.pid is not None:
            if process.is_alive():
                try:
                    process.terminate()
                    process.join(0.5)
                except Exception:
                    pass  # Terminate failure is not evidence of exit.
            if process.is_alive():
                process.kill()
                process.join(0.5)
            if process.is_alive():
                raise RuntimeError('worker still alive')
            process.join(0)
            if process.exitcode is None:
                raise RuntimeError('exit not observed')
        process.close()
    except Exception:
        raise FixtureDenied('WORKER_CLEANUP_FAILED') from None


def _supervise(*, halt_check, timeout_ms, target=_worker):
    """Private trusted failure-injection seam; not an agent-callable target."""
    _check_halt(halt_check)
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= MAX_PARENT_MS:
        raise FixtureDenied('INVALID_PROCESS_BUDGET')
    start = monotonic_ns()
    deadline = start + timeout_ms * _NS_PER_MS
    try:
        expected = _expected()
        context = multiprocessing.get_context('spawn')
        slot = context.RawArray('B', 64)
        process = context.Process(target=target, args=(slot,), daemon=True)
    except Exception:
        raise FixtureDenied('WORKER_SETUP_FAILED') from None
    try:
        _check_halt(halt_check)
        _remaining(start, deadline)
        try:
            process.start()
        except Exception:
            # A partial OS launch cannot be ruled out merely by a start error.
            raise FixtureDenied('WORKER_START_UNCONFIRMED') from None
        pid = process.pid
        if type(pid) is not int or pid <= 0 or pid == os.getpid():
            raise FixtureDenied('WORKER_ID_INVALID')
        while True:
            _check_halt(halt_check)
            process.join(min(_remaining(start, deadline), 0.025))
            if not process.is_alive():
                break
        _check_halt(halt_check)
        _remaining(start, deadline)
        if process.exitcode != 0:
            raise FixtureDenied('WORKER_EXIT_FAILED')
        if bytes(slot) != expected:
            raise FixtureDenied('INVALID_FIXTURE_RESULT')
    except FixtureDenied:
        raise
    except Exception:
        raise FixtureDenied('WORKER_SUPERVISION_FAILED') from None
    finally:
        _cleanup(process)
    _check_halt(halt_check)
    _remaining(start, deadline)
    return dict(format='nexus-sam-synthetic-process-v1', worker_pid=pid,
                worker_exit_observed=True, synthetic_cases=2,
                fixture_sha256=expected.decode('ascii'), **dict.fromkeys(_FLAGS, False))


def run_registration_fixture(*, approved=None, halt_check=None):
    """Explicitly approved local diagnostic only; no input, URL or real claim."""
    if approved is not True:
        raise FixtureDenied('FIXTURE_CONSENT_REQUIRED')
    return _supervise(halt_check=halt_check, timeout_ms=DEFAULT_PARENT_MS)
