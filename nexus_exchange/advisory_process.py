"""Fixed synthetic advisory child process, not an inference runtime or OS sandbox.

Only built-in code is dispatched. Shared slots are bounded; parent validates
all output after child exit. No tool execution, network or model weights.
"""
import json
import multiprocessing
import os
from datetime import datetime, timezone
from time import monotonic_ns

from .local_advisory import (
    MAX_REQUEST_BYTES, MAX_RESPONSE_BYTES, _digest, _json, _parse_advice,
    _permit, build_request, review_response,
)

from .advisory_fixture_transcript import FIXTURE_MODEL_SHA256, verify_fixed_fixture_transcript
MAX_PARENT_MS = 15000
DEFAULT_PARENT_MS = 12000
_FLAGS = ("network_enabled", "model_executed", "dispatch_enabled",
          "external_authority", "independently_verified", "execution_eligible")
_REQUEST_FLAGS = ("independently_verified", "execution_eligible", "external_authority", "dispatch_enabled")
_REQUEST_FIELDS = {"format", "model_sha256", "attempt", "created_at", "snapshot_sha256",
                   "packet_sha256", "source_hold", "fields", "request_sha256", *_REQUEST_FLAGS}


class ProcessDenied(PermissionError):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _check_halt(check):
    try:
        allowed = check() is False
    except Exception:
        allowed = False
    if not allowed:
        raise ProcessDenied("HALTED_OR_UNKNOWN")


def _request_bytes(request):
    # Private supervisor receives trusted projections only. Public entry point
    # constructs its request from the validated Council snapshot, not this hash.
    if (type(request) is not dict or set(request) not in (_REQUEST_FIELDS, _REQUEST_FIELDS | {"history_pin"})
            or request["format"] != "nexus-local-advice-request-v1"
            or request["model_sha256"] != FIXTURE_MODEL_SHA256
            or any(request[k] is not False for k in _REQUEST_FLAGS)
            or request["request_sha256"] != _digest({k:v for k,v in request.items() if k!="request_sha256"})):
        raise ValueError("exact synthetic advisory request required")
    if "history_pin" in request:
        from .advisory_history_pin import validate_history_pin
        validate_history_pin(request["history_pin"])
    raw = _json(request).encode("ascii")
    if not 1 <= len(raw) <= MAX_REQUEST_BYTES:
        raise ValueError("advisory request size")
    return raw


def _worker(raw, buffer, length):
    """Deterministically echo known field states; no reasoning model is loaded."""
    try:
        request = json.loads(raw.decode("ascii"))
        if _request_bytes(request) != raw:
            raise ValueError("request encoding")
        advice = [dict(field=row["field"], reason=row["state"],
                       reference_id=row["reference_ids"][0] if row["reference_ids"] else None)
                  for row in request["fields"]]
        reply = _json(dict(format="nexus-local-advice-response-v1",
                           request_sha256=request["request_sha256"],
                           model_sha256=request["model_sha256"], advice=advice)).encode("ascii")
        if not 1 <= len(reply) <= MAX_RESPONSE_BYTES:
            raise ValueError("response size")
        buffer[:len(reply)] = reply
        length.value = len(reply)
    except Exception:
        raise SystemExit(1) from None


def _cleanup(process):
    try:
        if process.pid is not None:
            if process.is_alive():
                try:
                    process.terminate()
                    process.join(0.5)
                except Exception:
                    # A failed terminate does not prove death; still try kill.
                    pass
            if process.is_alive():
                process.kill()
                process.join(0.5)
            if process.is_alive():
                raise RuntimeError("worker still alive")
            process.join(0)
            if process.exitcode is None:
                raise RuntimeError("worker exit unconfirmed")
        process.close()
    except Exception:
        raise ProcessDenied("WORKER_CLEANUP_FAILED") from None


def _remaining_budget(start, deadline):
    now = monotonic_ns()
    if type(now) is not int or now < start or now >= deadline:
        raise ProcessDenied("WORKER_DEADLINE")
    return deadline - now


def _supervise(request, *, halt_check, timeout_ms, target=_worker):
    """Private trusted failure-injection seam. Public caller cannot choose a target."""
    _check_halt(halt_check)
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= MAX_PARENT_MS:
        raise ValueError("invalid advisory process budget")
    start = monotonic_ns()
    if type(start) is not int:
        raise ProcessDenied("WORKER_DEADLINE")
    deadline = start + timeout_ms * 1_000_000
    previous = start

    def remaining_budget():
        # A clock regression between samples must not replenish the budget,
        # even if the new sample still follows the original start time.
        nonlocal previous
        remaining = _remaining_budget(previous, deadline)
        previous = deadline - remaining
        return remaining

    raw = _request_bytes(request)
    # Canonical copy so a caller cannot mutate the parent validation context.
    request = json.loads(raw.decode("ascii"))
    remaining_budget()
    context = multiprocessing.get_context("spawn")
    buffer = context.RawArray("B", MAX_RESPONSE_BYTES)
    length = context.RawValue("i", 0)
    process = context.Process(target=target, args=(raw, buffer, length), daemon=True)
    try:
        _check_halt(halt_check)
        # Never launch a child after validation or IPC setup exhausts the budget.
        remaining_budget()
        try:
            process.start()
        except Exception:
            raise ProcessDenied("WORKER_START_FAILED") from None
        pid = process.pid
        if type(pid) is not int or pid <= 0 or pid == os.getpid():
            raise ProcessDenied("WORKER_ID")
        while True:
            _check_halt(halt_check)
            remaining = remaining_budget()
            process.join(min(remaining / 1_000_000_000, 0.025))
            if not process.is_alive():
                break
        _check_halt(halt_check)
        remaining_budget()
        if process.exitcode != 0:
            raise ProcessDenied("WORKER_EXIT_FAILED")
        size = length.value
        if type(size) is not int or not 1 <= size <= MAX_RESPONSE_BYTES:
            raise ProcessDenied("RESULT_SIZE")
        reply = bytes(buffer[:size])
        try:
            review = _parse_advice(reply, request)
            # The fixed fixture is not an open-ended model. Verify its entire
            # deterministic transcript, not merely a valid subset of advice.
            expected = [dict(field=row["field"], reason=row["state"],
                             reference_id=row["reference_ids"][0] if row["reference_ids"] else None)
                        for row in request["fields"]]
            canonical = _json(dict(format="nexus-local-advice-response-v1",
                                   request_sha256=request["request_sha256"],
                                   model_sha256=request["model_sha256"], advice=expected)).encode("ascii")
            if reply != canonical:
                raise ValueError("incomplete or noncanonical fixture response")
        except (ValueError, TypeError, KeyError, RecursionError):
            raise ProcessDenied("INVALID_RESPONSE") from None
        _check_halt(halt_check)
        remaining_budget()
    finally:
        _cleanup(process)
    # Cleanup is part of successful completion, not a separate grace period.
    # On a failure, the finally block still drains the child; an uncertain
    # cleanup must retain its distinct fault classification.
    _check_halt(halt_check)
    elapsed = timeout_ms * 1_000_000 - remaining_budget()
    return dict(format="nexus-advisory-fixture-process-v1", worker_pid=pid,
                child_process_completed=True, worker_exit_code=0,
                parent_elapsed_ms=(elapsed+999999)//1000000, review=review,
                response=reply, **dict.fromkeys(_FLAGS, False))


def _require_fixture_completion(report, request):
    """Require an unambiguous exit from the fixed, default-budget supervisor.

    This is the supervisor's lifecycle receipt. The owner separately validates
    the raw response against the reserved request and the current Council scope.
    """
    fields = {"format", "worker_pid", "worker_exit_code", "child_process_completed",
              "parent_elapsed_ms", "response", "review", *_FLAGS}
    if (type(report) is not dict or set(report) != fields
            or report["format"] != "nexus-advisory-fixture-process-v1"
            or type(report["worker_pid"]) is not int
            or report["worker_pid"] <= 0 or report["worker_pid"] == os.getpid()
            or report["child_process_completed"] is not True
            or type(report["worker_exit_code"]) is not int or report["worker_exit_code"] != 0
            or type(report["parent_elapsed_ms"]) is not int
            or not 0 <= report["parent_elapsed_ms"] <= DEFAULT_PARENT_MS
            or type(report["response"]) is not bytes
            or not 1 <= len(report["response"]) <= MAX_RESPONSE_BYTES
            or type(report["review"]) is not dict
            or request["model_sha256"] != FIXTURE_MODEL_SHA256
            or any(report[key] is not False for key in _FLAGS)):
        raise ProcessDenied("WORKER_COMPLETION_UNCONFIRMED")
    # A successful exit alone cannot reconcile contradictory supervisor
    # evidence. Reconstruct the entire review before releasing the marker.
    try:
        verify_fixed_fixture_transcript(report["response"], request)
        expected = _parse_advice(report["response"], request)
        if _json(expected) != _json(report["review"]):
            raise ValueError("inconsistent fixture review")
    except (KeyError, ValueError, TypeError, RecursionError, OverflowError):
        raise ProcessDenied("WORKER_COMPLETION_UNCONFIRMED") from None


def run_advisory_fixture(snapshot, *, approved=None, halt_check=None, clock=None):
    """One explicitly consented synthetic process; no persistent reservation.

    The caller supplies a trusted local snapshot. Future runtime integration
    must independently re-inspect its saved-plan scope and bind a durable
    reservation before launching any actual inference worker.
    """
    _check_halt(halt_check)
    _permit(approved, False)
    clock = clock or (lambda: datetime.now(timezone.utc))
    request = build_request(snapshot, FIXTURE_MODEL_SHA256, 1, now=clock(), approved=approved, halted=False)
    result = _supervise(request, halt_check=halt_check, timeout_ms=DEFAULT_PARENT_MS)
    _check_halt(halt_check)
    _require_fixture_completion(result, request)
    checked = review_response(result.pop("response"), request, snapshot, now=clock(),
                              approved=approved, halted=False)
    if _json(checked) != _json(result["review"]):
        raise ProcessDenied("INVALID_RESPONSE")
    _check_halt(halt_check)
    return dict(result, report_sha256=_digest(result))
