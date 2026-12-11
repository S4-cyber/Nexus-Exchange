"""Select latest complete snapshots, never merge incremental OCDS releases."""
from decimal import Decimal
from math import isfinite

from .ocds_identity import release_identity
from .scout import _timestamp, _text

# A duplicate must preserve the parsed JSON types and Decimal representation.
# Bound recursive comparisons even for malformed, non-JSON Python callers.
_MAX_COMPARISON_DEPTH = 64


def _same_snapshot(left, right, depth=0):
    if depth > _MAX_COMPARISON_DEPTH or type(left) is not type(right):
        return False
    kind = type(left)
    if kind is dict:
        if (any(type(key) is not str for key in left)
                or any(type(key) is not str for key in right)
                or left.keys() != right.keys()):
            return False
        return all(_same_snapshot(value, right[key], depth + 1)
                   for key, value in left.items())
    if kind is list:
        return len(left) == len(right) and all(
            _same_snapshot(a, b, depth + 1) for a, b in zip(left, right))
    if kind is Decimal:
        return (left.is_finite() and right.is_finite()
                and left.as_tuple() == right.as_tuple())
    if kind is float:
        return isfinite(left) and isfinite(right) and left.hex() == right.hex()
    if kind in (str, int, bool, type(None)):
        return left == right
    return False


def select_snapshots(publisher, releases):
    latest = {}
    seen = {}
    chronology = {}
    for release in releases:
        key = release_identity(publisher, release)
        ocid = _text(release["ocid"], 256)
        if ocid != release["ocid"] or publisher != publisher.strip():
            raise ValueError("noncanonical identity")
        date = _timestamp(release.get("date"))
        if key in seen and not _same_snapshot(seen[key], release):
            raise ValueError("conflicting release identity")
        seen[key] = release
        # Check the entire history, not just the current maximum.
        instant = (ocid, date)
        if instant in chronology and not _same_snapshot(chronology[instant], release):
            raise ValueError("ambiguous release chronology")
        chronology[instant] = release
        previous = latest.get(ocid)
        if previous is None or date > previous[0]:
            latest[ocid] = (date, release)
    return tuple(latest[k][1] for k in sorted(latest))
