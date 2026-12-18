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
from .opportunity_archive import OpportunityArchive, inspect_archive_pins
from .scout import _timestamp

FORMAT = "nexus-deal-scenario-v1"
PINNED_FORMAT = "nexus-deal-scenario-v2"
PARTY_PINNED_FORMAT = "nexus-deal-scenario-v3"
FULL_PINNED_FORMAT = "nexus-deal-scenario-v4"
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


def scenario_assertions_sha256(manifest):
    """Hash all V4 declarations before adding scenario_assertions_sha256.

    This identifies exact input content, not verified facts or approval. Domain
    validation and archive revalidation still occur during evaluation.
    """
    return hashlib.sha256(_encode_scenario_assertions(manifest)).hexdigest()


def _encode_scenario_assertions(manifest):
    fields = _FIELDS | {"archive_observation_sha256", "counterparty_assertions_sha256"}
    if type(manifest) is not dict or set(manifest) != fields or manifest["format"] != FULL_PINNED_FORMAT:
        raise ValueError("invalid full scenario assertion schema")
    for name in ("opportunity_key", "archive_observation_sha256", "counterparty_assertions_sha256"):
        value = manifest[name]
        if type(value) is not str or not re.fullmatch("[0-9a-f]{64}", value):
            raise ValueError("invalid full scenario assertion scope")

    # Valid scenario declarations use only strings, objects and arrays.
    # Bound direct helper inputs too, without coercing numeric or custom types.
    budget = MAX_BYTES
    def check(value, depth=0):
        nonlocal budget
        budget -= 1
        if depth > 6 or budget < 0:
            raise ValueError("scenario assertions exceed limits")
        if type(value) is str:
            budget -= len(value)
            if budget < 0:
                raise ValueError("scenario assertions exceed limits")
        elif type(value) is dict:
            for key, item in value.items():
                if type(key) is not str:
                    raise ValueError("scenario assertion keys must be strings")
                check(key, depth+1)
                check(item, depth+1)
        elif type(value) is list:
            for item in value:
                check(item, depth+1)
        else:
            raise ValueError("scenario assertions require JSON string leaves")
    check(manifest)
    encoded = json.dumps(manifest, sort_keys=True, ensure_ascii=True,
                         separators=(",", ":"), allow_nan=False).encode("ascii")
    if len(encoded) > MAX_BYTES:
        raise ValueError("scenario assertions exceed limits")
    return encoded


def _evaluation_time(halted, now):
    decision = decide(Action.SIMULATE, halted=halted)
    if not decision.allowed:
        raise PermissionError(decision.reason)
    now = datetime.now(timezone.utc) if now is None else now
    if type(now) is not datetime or now.utcoffset() is None:
        raise ValueError("aware evaluation time required")
    return now.astimezone(timezone.utc)


def prepare_full_scenario(declarations, archive_path, *, halted=None, now=None):
    """Prepare V4 bytes and a local review report from an explicit archive pin.

    The caller supplies all declarations except the format and assertion digests.
    Never select or replace the archive pin, write files, or grant authority.
    Both returned values describe the same bounded serialized input.
    """
    now = _evaluation_time(halted, now)
    fields = (_FIELDS - {"format"}) | {"archive_observation_sha256"}
    if type(declarations) is not dict or set(declarations) != fields:
        raise ValueError("invalid scenario preparation declarations")
    manifest = dict(declarations, format=FULL_PINNED_FORMAT,
                    counterparty_assertions_sha256="0" * 64)
    # Validate bounds before party normalization, and detach caller-owned data.
    manifest = json.loads(_encode_scenario_assertions(manifest))
    manifest["counterparty_assertions_sha256"] = counterparty_assertions_sha256(
        manifest["buyer"], manifest["supplier"], opportunity_key=manifest["opportunity_key"],
        archive_observation_sha256=manifest["archive_observation_sha256"])
    manifest["scenario_assertions_sha256"] = scenario_assertions_sha256(manifest)
    raw = json.dumps(manifest, sort_keys=True, ensure_ascii=True,
                     separators=(",", ":"), allow_nan=False).encode("ascii")
    return raw, _evaluate_scenario_bytes(raw, archive_path, halted=halted, now=now)


def evaluate_scenario(path, archive_path, *, halted=None, now=None):
    """Resolve an explicit historical snapshot and screen supplied counterparty terms."""
    now = _evaluation_time(halted, now)
    with Path(path).open("rb") as file:
        raw = file.read(MAX_BYTES+1)
    return _evaluate_scenario_bytes(raw, archive_path, halted=halted, now=now)


def _parse_scenario_bytes(raw):
    if len(raw)>MAX_BYTES:
        raise ValueError("scenario file exceeds limit")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs,
            parse_constant=_constant,parse_int=_integer,parse_float=_decimal)
    except (UnicodeError,RecursionError) as exc:
        raise ValueError("invalid scenario JSON") from exc
    if type(data) is not dict or data.get("format") not in (FORMAT, PINNED_FORMAT, PARTY_PINNED_FORMAT, FULL_PINNED_FORMAT):
        raise ValueError("invalid scenario manifest")
    full_pinned = data["format"] == FULL_PINNED_FORMAT
    party_pinned = data["format"] in (PARTY_PINNED_FORMAT, FULL_PINNED_FORMAT)
    pinned = data["format"] in (PINNED_FORMAT, PARTY_PINNED_FORMAT, FULL_PINNED_FORMAT)
    fields = _FIELDS | {"archive_observation_sha256"} if pinned else _FIELDS
    if party_pinned:
        fields = fields | {"counterparty_assertions_sha256"}
    if full_pinned:
        fields = fields | {"scenario_assertions_sha256"}
    if set(data) != fields:
        raise ValueError("invalid scenario manifest")
    if full_pinned:
        full_pin = data["scenario_assertions_sha256"]
        if type(full_pin) is not str or not re.fullmatch("[0-9a-f]{64}", full_pin):
            raise ValueError("invalid scenario assertions fingerprint")
        assertions = {k: v for k, v in data.items() if k != "scenario_assertions_sha256"}
        if scenario_assertions_sha256(assertions) != full_pin:
            raise ValueError("scenario assertions fingerprint changed")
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
    return data, key, stamp, expected


def _check_reference_scope(connection, halted):
    decision = decide(Action.RESEARCH_LOCAL, halted=halted)
    if not decision.allowed:
        raise PermissionError(decision.reason)
    if not connection.in_transaction or connection.execute('PRAGMA query_only').fetchone() != (1,):
        raise ValueError('read-only archive snapshot required')


def _collect_scenario_references(manifests):
    if (type(manifests) not in (list, tuple) or not 1 <= len(manifests) <= 32
            or any(type(raw) is not bytes or len(raw) > MAX_BYTES for raw in manifests)
            or sum(map(len, manifests)) > 8 * MAX_BYTES):
        raise ValueError('bounded scenario reference batch required')
    pins = {}
    unpinned = 0
    for raw in manifests:
        _, key, stamp, digest = _parse_scenario_bytes(raw)
        if digest is None:
            unpinned += 1
            continue
        identity = (key, stamp.isoformat(timespec='microseconds'))
        if identity in pins and pins[identity] != digest:
            raise ValueError('conflicting scenario archive pins')
        pins[identity] = digest
    return pins, unpinned


def _count_archive_references(connection, pins):
    counts = dict(matched=0, missing=0, mismatched=0)
    if pins:
        report = inspect_archive_pins(connection, [
            dict(opportunity_key=key, retrieved_at=stamp, archive_observation_sha256=digest)
            for (key, stamp), digest in pins.items()])
        counts = {name: report[name] for name in counts}
    return counts


def inspect_scenario_references(connection, manifests, *, halted=None):
    """Inspect explicitly supplied scenario bytes, not all durable references.

    Structural and content-pin validation is shared with scenario evaluation;
    no deal evaluation, file discovery, current eligibility or removal follows.
    Legacy unpinned manifests prevent even supplied-reference completeness.
    """
    _check_reference_scope(connection, halted)
    pins, unpinned = _collect_scenario_references(manifests)
    counts = _count_archive_references(connection, pins)
    return dict(manifests=len(manifests), unpinned_manifests=unpinned,
                distinct_pins=len(pins), **counts,
                supplied_references_matched=unpinned == 0 and counts['matched'] == len(pins),
                reference_coverage_verified=False, removal_authorized=False)


def _prepared_reference_manifests(bundles):
    if (type(bundles) not in (list, tuple) or not 1 <= len(bundles) <= 8
            or any(type(raw) is not bytes or len(raw) > 8 * MAX_BYTES for raw in bundles)
            or sum(map(len, bundles)) > 16 * MAX_BYTES):
        raise ValueError('bounded prepared bundle batch required')
    manifests = []
    for raw in bundles:
        try:
            bundle = json.loads(raw.decode('utf-8'), object_pairs_hook=_pairs,
                parse_constant=_constant, parse_int=_integer, parse_float=_decimal)
        except (UnicodeError, RecursionError) as exc:
            raise ValueError('invalid prepared bundle JSON') from exc
        if (type(bundle) is not dict or set(bundle) != {
                'format', 'scope', 'external_authority', 'manifest_json', 'report'}
                or bundle['format'] != 'nexus-prepared-deal-v1'
                or bundle['scope'] != 'Offline declarations; unverified assumptions; no commercial authority'
                or bundle['external_authority'] is not False
                or type(bundle['manifest_json']) is not str):
            raise ValueError('invalid prepared bundle schema')
        try:
            manifest = bundle['manifest_json'].encode('ascii')
        except UnicodeError as exc:
            raise ValueError('invalid prepared manifest encoding') from exc
        data, key, stamp, digest = _parse_scenario_bytes(manifest)
        report = bundle['report']
        if (data['format'] != FULL_PINNED_FORMAT or type(report) is not dict
                or set(report) != {'format', 'scope', 'evaluated_at', 'input_sha256',
                    'observation', 'assessment', 'archive_observation_sha256',
                    'counterparty_assertions_sha256', 'scenario_assertions_sha256'}
                or report['format'] != 'nexus-deal-report-v4'
                or report['scope'] != 'Historical scenario; unverified assumptions; no commercial authority'
                or report['input_sha256'] != hashlib.sha256(manifest).hexdigest()
                or report['archive_observation_sha256'] != digest
                or report['counterparty_assertions_sha256'] != data['counterparty_assertions_sha256']
                or report['scenario_assertions_sha256'] != data['scenario_assertions_sha256']):
            raise ValueError('prepared report reference mismatch')
        observation = report['observation']
        opportunity = observation.get('opportunity') if type(observation) is dict else None
        assessment = report['assessment']
        if (type(opportunity) is not dict or opportunity.get('key') != key
                or _timestamp(opportunity.get('retrieved_at')) != stamp
                or type(assessment) is not dict or assessment.get('external_authority') is not False):
            raise ValueError('prepared report reference scope mismatch')
        manifests.append(manifest)
    return manifests


def inspect_prepared_scenario_references(connection, bundles, *, halted=None):
    """Inspect selected prepared bundles; not assessment or global coverage proof."""
    _check_reference_scope(connection, halted)
    manifests = _prepared_reference_manifests(bundles)
    result = inspect_scenario_references(connection, manifests, halted=halted)
    return dict(result, bundles=len(bundles), report_assessments_verified=False)


def _collect_report_references(reports):
    if (type(reports) not in (list, tuple) or not 1 <= len(reports) <= 32
            or any(type(raw) is not bytes or len(raw) > MAX_BYTES for raw in reports)
            or sum(map(len, reports)) > 8 * MAX_BYTES):
        raise ValueError('bounded scenario report batch required')
    versions = ('nexus-deal-report-v1', 'nexus-deal-report-v2',
                'nexus-deal-report-v3', 'nexus-deal-report-v4')
    pin_fields = ('archive_observation_sha256', 'counterparty_assertions_sha256',
                  'scenario_assertions_sha256')
    pins = {}
    unpinned = 0
    for raw in reports:
        try:
            report = json.loads(raw.decode('utf-8'), object_pairs_hook=_pairs,
                parse_constant=_constant, parse_int=_integer, parse_float=_decimal)
        except (UnicodeError, RecursionError) as exc:
            raise ValueError('invalid scenario report JSON') from exc
        if type(report) is not dict or report.get('format') not in versions:
            raise ValueError('invalid scenario report format')
        fields = pin_fields[:versions.index(report['format'])]
        if (set(report) != {'format', 'scope', 'evaluated_at', 'input_sha256',
                           'observation', 'assessment'} | set(fields)
                or report['scope'] != 'Historical scenario; unverified assumptions; no commercial authority'):
            raise ValueError('invalid scenario report schema')
        for field in ('input_sha256',) + fields:
            value = report[field]
            if type(value) is not str or not re.fullmatch('[0-9a-f]{64}', value):
                raise ValueError('invalid scenario report fingerprint')
        _timestamp(report['evaluated_at'])
        assessment, observation = report['assessment'], report['observation']
        opportunity = observation.get('opportunity') if type(observation) is dict else None
        if (type(assessment) is not dict or assessment.get('external_authority') is not False
                or type(opportunity) is not dict):
            raise ValueError('offline report reference required')
        key = opportunity.get('key')
        if type(key) is not str or not re.fullmatch('[0-9a-f]{64}', key):
            raise ValueError('invalid report opportunity key')
        stamp = _timestamp(opportunity.get('retrieved_at')).isoformat(timespec='microseconds')
        if not fields:
            unpinned += 1
            continue
        identity = (key, stamp)
        digest = report['archive_observation_sha256']
        if identity in pins and pins[identity] != digest:
            raise ValueError('conflicting scenario report archive pins')
        pins[identity] = digest
    return pins, unpinned


def inspect_scenario_report_references(connection, reports, *, halted=None):
    """Inspect declared historical pins, not report authenticity or assessment validity."""
    _check_reference_scope(connection, halted)
    pins, unpinned = _collect_report_references(reports)
    counts = _count_archive_references(connection, pins)
    return dict(reports=len(reports), unpinned_reports=unpinned,
                distinct_pins=len(pins), **counts,
                supplied_references_matched=unpinned == 0 and counts['matched'] == len(pins),
                report_inputs_verified=False, report_assessments_verified=False,
                reference_coverage_verified=False, removal_authorized=False)


def inspect_mixed_scenario_references(connection, *, manifests=(), bundles=(),
                                      reports=(), halted=None):
    """Inspect explicitly selected carriers in one query-only snapshot.

    Retain the existing per-carrier limits and cap the combined selection at
    32 documents and 4 MiB. Deduplicate exact historical pins across carriers
    and reject conflicting identities before archive lookup. This does not
    authenticate assessments, discover other references or authorize removal.
    """
    _check_reference_scope(connection, halted)
    groups = (manifests, bundles, reports)
    if (any(type(group) not in (list, tuple) for group in groups)
            or not 1 <= sum(map(len, groups)) <= 32
            or len(bundles) > 8
            or any(type(raw) is not bytes for group in groups for raw in group)
            or sum(len(raw) for group in groups for raw in group) > 16 * MAX_BYTES):
        raise ValueError('bounded mixed scenario reference batch required')
    pins = {}
    unpinned = 0
    collected = []
    if manifests:
        collected.append(_collect_scenario_references(manifests))
    if bundles:
        collected.append(_collect_scenario_references(_prepared_reference_manifests(bundles)))
    if reports:
        collected.append(_collect_report_references(reports))
    for group_pins, legacy in collected:
        unpinned += legacy
        for identity, digest in group_pins.items():
            if identity in pins and pins[identity] != digest:
                raise ValueError('conflicting mixed scenario archive pins')
            pins[identity] = digest
    counts = _count_archive_references(connection, pins)
    return dict(manifests=len(manifests), bundles=len(bundles), reports=len(reports),
                unpinned_documents=unpinned, distinct_pins=len(pins), **counts,
                supplied_references_matched=unpinned == 0 and counts['matched'] == len(pins),
                report_inputs_verified=False, report_assessments_verified=False,
                reference_coverage_verified=False, removal_authorized=False)


def _evaluate_scenario_bytes(raw, archive_path, *, halted, now):
    data, key, stamp, expected = _parse_scenario_bytes(raw)
    pinned = expected is not None
    party_pinned = data["format"] in (PARTY_PINNED_FORMAT, FULL_PINNED_FORMAT)
    full_pinned = data["format"] == FULL_PINNED_FORMAT
    party_pin = data.get("counterparty_assertions_sha256")
    full_pin = data.get("scenario_assertions_sha256")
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
    if full_pinned:
        report.update(format="nexus-deal-report-v4", scenario_assertions_sha256=full_pin)
    return json.loads(json.dumps(report,default=_serialize,allow_nan=False))


def prepare_scenario_file(path, archive_path, *, halted=None, now=None):
    """Read explicit declarations and return an exportable offline review bundle.

    The embedded manifest string preserves the exact prepared ASCII bytes;
    the bundle itself is a report, not an importable scenario or approval.
    """
    now = _evaluation_time(halted, now)
    with Path(path).open("rb") as file:
        raw = file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("scenario declarations exceed limit")
    try:
        declarations = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs,
            parse_constant=_constant, parse_int=_integer, parse_float=_decimal)
    except (UnicodeError, RecursionError) as exc:
        raise ValueError("invalid scenario declarations JSON") from exc
    if type(declarations) is not dict:
        raise ValueError("scenario declarations object required")
    manifest, report = prepare_full_scenario(declarations, archive_path,
                                             halted=halted, now=now)
    return dict(format="nexus-prepared-deal-v1",
                scope="Offline declarations; unverified assumptions; no commercial authority",
                external_authority=False, manifest_json=manifest.decode("ascii"),
                report=report)


def inspect_scenario_files(paths, archive_path, *, halted=None, halt_check=None):
    """Read only the selected trusted local JSON files; never scan directories."""
    def check():
        live = halt_check() if callable(halt_check) else False if halt_check is None else None
        if not decide(Action.RESEARCH_LOCAL, halted=halted).allowed or live is not False:
            raise PermissionError('HALTED_OR_UNKNOWN')

    check()
    from .deliverable_files import read_selected_json

    if type(paths) not in (list, tuple) or not 1 <= len(paths) <= 32:
        raise ValueError('bounded selected reference file list required')
    groups = dict(manifests=[], bundles=[], reports=[])
    remaining = 16 * MAX_BYTES
    for path in paths:
        check()
        if remaining <= 0:
            raise ValueError('selected reference byte budget exceeded')
        raw = read_selected_json(path, maximum=min(8 * MAX_BYTES, remaining),
                                 halted=halted, halt_check=halt_check)
        remaining -= len(raw)
        try:
            document = json.loads(raw.decode('utf-8'), object_pairs_hook=_pairs,
                parse_constant=_constant, parse_int=_integer, parse_float=_decimal)
        except (UnicodeError, RecursionError) as exc:
            raise ValueError('invalid selected reference JSON') from exc
        fmt = document.get('format') if type(document) is dict else None
        if fmt in (FORMAT, PINNED_FORMAT, PARTY_PINNED_FORMAT, FULL_PINNED_FORMAT):
            kind = 'manifests'
        elif fmt == 'nexus-prepared-deal-v1':
            kind = 'bundles'
        elif fmt in ('nexus-deal-report-v1', 'nexus-deal-report-v2',
                     'nexus-deal-report-v3', 'nexus-deal-report-v4'):
            kind = 'reports'
        else:
            raise ValueError('unsupported selected reference format')
        groups[kind].append(raw)
        # Reject per-carrier limits before reading another file. The shared
        # inspector independently enforces them and all semantic checks.
        maximum = 8 * MAX_BYTES if kind == 'bundles' else MAX_BYTES
        budget = 16 * MAX_BYTES if kind == 'bundles' else 8 * MAX_BYTES
        if (len(raw) > maximum or sum(map(len, groups[kind])) > budget
                or (kind == 'bundles' and len(groups[kind]) > 8)):
            raise ValueError('selected reference carrier limit exceeded')
    check()
    with OpportunityArchive.open_read_only(Path(archive_path).absolute()) as archive:
        result = inspect_mixed_scenario_references(archive.db, halted=halted, **groups)
    check()
    return result
