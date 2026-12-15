"""Explicit local export of exact prepared V4 scenario bytes, never authority."""
import hashlib
import json
from pathlib import Path
import re

MAX_BYTES = 256 * 1024
PINS = ("archive_observation_sha256", "counterparty_assertions_sha256",
        "scenario_assertions_sha256")


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate manifest member")
        result[key] = value
    return result


def _constant(_value):
    raise ValueError("nonfinite manifest number")


def prepared_manifest_bytes(bundle):
    """Check local report/manifest correspondence; not source or approval verification."""
    if (type(bundle) is not dict or bundle.get("format") != "nexus-prepared-deal-v1"
            or bundle.get("external_authority") is not False):
        raise ValueError("prepared offline bundle required")
    manifest = bundle.get("manifest_json")
    report = bundle.get("report")
    if (type(manifest) is not str or not 0 < len(manifest) <= MAX_BYTES
            or type(report) is not dict or report.get("format") != "nexus-deal-report-v4"):
        raise ValueError("invalid prepared bundle")
    assessment = report.get("assessment")
    if type(assessment) is not dict or assessment.get("external_authority") is not False:
        raise ValueError("offline assessment required")
    try:
        raw = manifest.encode("ascii")
        data = json.loads(raw, object_pairs_hook=_pairs, parse_constant=_constant)
    except (UnicodeError, RecursionError) as exc:
        raise ValueError("invalid prepared manifest") from exc
    if type(data) is not dict or data.get("format") != "nexus-deal-scenario-v4":
        raise ValueError("V4 manifest required")
    if report.get("input_sha256") != hashlib.sha256(raw).hexdigest():
        raise ValueError("prepared manifest digest changed")
    for key in PINS:
        pin = data.get(key)
        if type(pin) is not str or not re.fullmatch("[0-9a-f]{64}", pin) or report.get(key) != pin:
            raise ValueError("prepared manifest pin changed")
    return raw


def export_prepared_manifest(path, bundle, *, halted=None):
    """Create a new local file only; never overwrite an existing destination."""
    if halted is not False:
        raise PermissionError("research halted or halt state unknown")
    raw = prepared_manifest_bytes(bundle)
    with Path(path).open("xb") as file:
        file.write(raw)
