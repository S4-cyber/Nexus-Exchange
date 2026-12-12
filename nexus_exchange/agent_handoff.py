"""Read-only structured agent coordination; never grants external authority.

Concept adapted from msitarzewski/agency-agents (MIT).
Pinned upstream: 8ae6164602c95ca78828b148b9052460ee426885.
"""
from dataclasses import dataclass, asdict, fields
from enum import Enum
import re

MAX_ATTEMPTS = 3
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")
_ALLOWED_VERDICTS = frozenset({"PASS", "FAIL"})


def _nonblank(value: object, limit: int = 2048) -> str:
    if type(value) is not str or not 0 < len(value) <= limit or not value.strip():
        raise ValueError("expected bounded nonblank string")
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("control characters forbidden")
    # JSON ASCII escaping aliases a surrogate pair with a supplementary scalar.
    # Reject non-scalar code points before canonicalization or evidence matching.
    if any(0xD800 <= ord(c) <= 0xDFFF for c in value):
        raise ValueError("surrogate code points forbidden")
    return value.strip()


def _items(value: object, *, limit: int = 16) -> tuple[str, ...]:
    if type(value) not in (tuple, list) or not 1 <= len(value) <= limit:
        raise ValueError("expected nonempty bounded sequence")
    result = tuple(_nonblank(v, 512) for v in value)
    if len(set(result)) != len(result):
        raise ValueError("duplicated sequence members")
    return result


@dataclass(frozen=True, slots=True)
class AgentHandoff:
    task_id: str
    from_role: str
    to_role: str
    objective: str
    acceptance_criteria: tuple[str, ...]
    source_references: tuple[str, ...]
    constraints: tuple[str, ...]
    attempt: int


def parse_handoff(raw: object) -> AgentHandoff:
    """Strictly validate a proposed handoff; never infer execution authority."""
    required = {"task_id", "from_role", "to_role", "objective",
                "acceptance_criteria", "source_references", "constraints", "attempt"}
    # Reject non-string keys before any hashing or equality against the schema.
    if type(raw) is not dict or len(raw) != len(required):
        raise ValueError("invalid handoff schema")
    try:
        entries = tuple(raw.items())
    except RuntimeError:
        raise ValueError("invalid handoff schema") from None
    if (len(entries) != len(required)
            or any(type(key) is not str for key, _ in entries)):
        raise ValueError("invalid handoff schema")
    raw = dict(entries)
    if set(raw) != required:
        raise ValueError("invalid handoff schema")
    task_id = _nonblank(raw["task_id"], 128)
    if not _ID.fullmatch(task_id):
        raise ValueError("invalid task identifier")
    attempt = raw["attempt"]
    if type(attempt) is not int or not 1 <= attempt <= MAX_ATTEMPTS:
        raise ValueError("attempt must be an integer from 1 to 3")
    return AgentHandoff(
        task_id=task_id,
        from_role=_nonblank(raw["from_role"], 64),
        to_role=_nonblank(raw["to_role"], 64),
        objective=_nonblank(raw["objective"]),
        acceptance_criteria=_items(raw["acceptance_criteria"]),
        source_references=_items(raw["source_references"]),
        constraints=_items(raw["constraints"]),
        attempt=attempt,
    )


def _validated_handoff(handoff: AgentHandoff) -> AgentHandoff:
    """Validate shallow field values before recursively serializing anything."""
    if type(handoff) is not AgentHandoff:
        raise ValueError("invalid handoff")
    try:
        raw = {field.name: getattr(handoff, field.name)
               for field in fields(AgentHandoff)}
    except AttributeError:
        raise ValueError("invalid handoff") from None
    return parse_handoff(raw)


class NextStep(str, Enum):
    ADVANCE = "ADVANCE"
    NEEDS_EVIDENCE = "NEEDS_EVIDENCE"
    RETRY = "RETRY"
    ESCALATE = "ESCALATE"


def review_handoff(handoff: AgentHandoff, *, verdict: str,
                   evidence: object) -> NextStep:
    """Incomplete evidence prevents advance; unresolved final attempt escalates.

    This function validates evidence *references*, not their truth. An
    independent verifier must validate referenced evidence before release.
    """
    if type(handoff) is not AgentHandoff or type(verdict) is not str or verdict not in _ALLOWED_VERDICTS:
        raise ValueError("invalid handoff or verdict")
    handoff = _validated_handoff(handoff)
    if type(evidence) not in (list, tuple):
        raise ValueError("invalid evidence collection")
    if len(evidence) > 32:
        raise ValueError("too many evidence references")
    proofs = tuple(_nonblank(item, 512) for item in evidence)
    if len(set(proofs)) != len(proofs):
        raise ValueError("duplicate evidence references")
    if verdict == "PASS":
        if not proofs or len(proofs) < len(handoff.acceptance_criteria):
            return NextStep.ESCALATE if handoff.attempt == MAX_ATTEMPTS else NextStep.NEEDS_EVIDENCE
        return NextStep.ADVANCE
    return NextStep.ESCALATE if handoff.attempt == MAX_ATTEMPTS else NextStep.RETRY


def action_authorized_by_handoff(action: object) -> bool:
    """Agent handoffs are never credentials or grants of side-effect authority."""
    _nonblank(action, 128)
    return False


def handoff_sha256(handoff: AgentHandoff) -> str:
    """Versioned digest of the entire validated handoff, including its attempt."""
    import hashlib
    import json

    if type(handoff) is not AgentHandoff:
        raise ValueError("invalid handoff")
    canonical = _validated_handoff(handoff)
    payload = json.dumps(asdict(canonical), sort_keys=True, ensure_ascii=True,
                         separators=(",", ":")).encode("ascii")
    return hashlib.sha256(b"nexus-handoff-v1\0" + payload).hexdigest()


def review_verified_handoff(handoff: AgentHandoff, *, verdict: str,
                            expected_handoff_sha256: str,
                            expected_evidence_sha256: dict,
                            evidence_artifacts: dict) -> NextStep:
    """Check criterion-specific artifact bytes against independently trusted pins.

    The caller must obtain the pins and verdict from an independent trusted
    reviewer, not the proposing agent. No storage, I/O, semantic validation,
    reviewer authentication or external action authorization is provided here.
    ADVANCE refers only to a non-privileged workflow stage.
    """
    import hashlib

    if type(handoff) is not AgentHandoff or type(verdict) is not str or verdict not in _ALLOWED_VERDICTS:
        raise ValueError("invalid handoff or verdict")
    handoff = _validated_handoff(handoff)
    criteria = set(handoff.acceptance_criteria)

    def valid_digest(value):
        return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None

    if not valid_digest(expected_handoff_sha256):
        raise ValueError("invalid handoff digest")
    # Snapshot the bounded mappings before validation. Values admitted below
    # are immutable primitives; subsequent caller mutations cannot change the
    # evidence under review. The caller must synchronize capture of the two
    # mappings with its trusted reviewer; this is not a revocation mechanism.
    if (type(expected_evidence_sha256) is not dict or len(expected_evidence_sha256) > len(criteria)
            or type(evidence_artifacts) is not dict or len(evidence_artifacts) > len(criteria)):
        raise ValueError("invalid review mappings")
    expected_evidence_sha256 = expected_evidence_sha256.copy()
    evidence_artifacts = evidence_artifacts.copy()
    if (type(expected_evidence_sha256) is not dict or len(expected_evidence_sha256) != len(criteria)
            or any(type(k) is not str or k not in criteria or not valid_digest(v)
                   for k, v in expected_evidence_sha256.items())):
        raise ValueError("invalid criterion pins")
    if (type(evidence_artifacts) is not dict or len(evidence_artifacts) > len(criteria)
            or any(type(k) is not str or k not in criteria or type(v) is not bytes
                   or not 1 <= len(v) <= 1048576 for k, v in evidence_artifacts.items())):
        raise ValueError("invalid evidence artifacts")
    if verdict == "FAIL":
        return NextStep.ESCALATE if handoff.attempt == MAX_ATTEMPTS else NextStep.RETRY
    if (handoff_sha256(handoff) != expected_handoff_sha256
            or len(evidence_artifacts) != len(criteria)
            or any(hashlib.sha256(v).hexdigest() != expected_evidence_sha256[k]
                   for k, v in evidence_artifacts.items())):
        return NextStep.ESCALATE if handoff.attempt == MAX_ATTEMPTS else NextStep.NEEDS_EVIDENCE
    return NextStep.ADVANCE
