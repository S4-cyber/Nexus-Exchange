"""Strict local scenario manifest; never dispatch or treat historical evidence as live."""
from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
from .economics import assess_deal
from .governor import Action, decide
from .local_import import _pairs, _constant, _integer, _decimal
from .opportunity_archive import OpportunityArchive
from .scout import _timestamp

FORMAT = "nexus-deal-scenario-v1"
PINNED_FORMAT = "nexus-deal-scenario-v2"
PARTY_PINNED_FORMAT = "nexus-deal-scenario-v3"
_FIELDS = {"format", "opportunity_key", "retrieved_at", "buyer", "supplier",
           "classifications", "region", "terms"}
MAX_BYTES = 256 * 1024

def _serialize(value):
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError("unsupported report value")

def counterparty_assertions_sha256(buyer, supplier, *, opportunity_key,
                                   archive_observation_sha256):
    """Pin exact declared parties to role slots and one compiled observation.

    This is local content identity, not source authentication or consent.
    Object member order is immaterial; array order and text are preserved.
    """
    from .atlas import normalize_party

    for value in (opportunity_key, archive_observation_sha256):
        if type(value) is not str or not re.fullmatch("[0-9a-f]{64}", value):
            raise ValueError("invalid counterparty assertion scope")
    normalize_party(buyer)
    normalize_party(supplier)
    payload = dict(format="nexus-counterparty-assertions-v1",
        opportunity_key=opportunity_key,
        archive_observation_sha256=archive_observation_sha256,
        buyer=buyer, supplier=supplier)
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=True,
                         separators=(",", ":"), allow_nan=False).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def evaluate_scenario(path, archive_path, *, halted=None, now=None):
    """Resolve an explicit historical snapshot and screen supplied counterparty terms."""
    decision = decide(Action.SIMULATE, halted=halted)
    if not decision.allowed:
        raise PermissionError(decision.reason)
    now = datetime.now(timezone.utc) if now is None else now
    if type(now) is not datetime or now.utcoffset() is None:
        raise ValueError("aware evaluation time required")
    now = now.astimezone(timezone.utc)
    with Path(path).open("rb") as file:
        raw = file.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:
        raise ValueError("scenario file exceeds limit")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs,
            parse_constant=_constant,parse_int=_integer,parse_float=_decimal)
    except (UnicodeError,RecursionError) as exc:
        raise ValueError("invalid scenario JSON") from exc
    if type(data) is not dict or data.get("format") not in (FORMAT, PINNED_FORMAT, PARTY_PINNED_FORMAT):
        raise ValueError("invalid scenario manifest")
    party_pinned = data["format"] == PARTY_PINNED_FORMAT
    pinned = data["format"] in (PINNED_FORMAT, PARTY_PINNED_FORMAT)
    fields = _FIELDS | {"archive_observation_sha256"} if pinned else _FIELDS
    if party_pinned:
        fields = fields | {"counterparty_assertions_sha256"}
    if set(data) != fields:
        raise ValueError("invalid scenario manifest")
    expected = data.get("archive_observation_sha256")
    if pinned and (type(expected) is not str or not re.fullmatch("[0-9a-f]{64}", expected)):
        raise ValueError("invalid archive observation fingerprint")
    key = data["opportunity_key"]
    if type(key) is not str or not re.fullmatch("[0-9a-f]{64}",key):
        raise ValueError("invalid opportunity key")
    stamp = _timestamp(data["retrieved_at"])
    if party_pinned:
        party_pin = data["counterparty_assertions_sha256"]
        if type(party_pin) is not str or not re.fullmatch("[0-9a-f]{64}", party_pin):
            raise ValueError("invalid counterparty assertions fingerprint")
        if counterparty_assertions_sha256(data["buyer"], data["supplier"],
                opportunity_key=key, archive_observation_sha256=expected) != party_pin:
            raise ValueError("counterparty assertions fingerprint changed")
    # Scope before limiting: unrelated observations must not displace or
    # invalidate the selected release. Never fall back to an older snapshot.
    # Use the existing read-only snapshot; evaluation must never initialize
    # or migrate an archive. The v2 pin is the canonical compiled archive
    # payload digest, not a raw source or Scout lead digest.
    with OpportunityArchive.open_read_only(Path(archive_path).absolute()) as archive:
        history = archive.history_for(key,now=now,limit=1)
        if not history:
            raise ValueError("opportunity absent from archive")
        observation = history[0].observation
        if observation.opportunity.retrieved_at != stamp:
            raise ValueError("selected observation is absent or superseded")
        if pinned and archive.match_latest_observation(observation, now=now) != expected:
            raise ValueError("archive observation fingerprint changed")
    result = assess_deal(observation.opportunity,data["buyer"],data["supplier"],
        classifications=data["classifications"],region=data["region"],terms=data["terms"],
        now=now,halted=halted)
    report = dict(format="nexus-deal-report-v1", scope="Historical scenario; unverified assumptions; no commercial authority",
        evaluated_at=now.isoformat(),input_sha256=hashlib.sha256(raw).hexdigest(),
        observation=asdict(observation),assessment=asdict(result))
    if pinned:
        report.update(format="nexus-deal-report-v2", archive_observation_sha256=expected)
    if party_pinned:
        report.update(format="nexus-deal-report-v3", counterparty_assertions_sha256=party_pin)
    return json.loads(json.dumps(report,default=_serialize,allow_nan=False))
