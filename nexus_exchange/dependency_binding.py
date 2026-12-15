"""Bind pinned dependency declarations to measured bytes in an owner-selected root.

No Windows loader resolution, OS attestation, evidence authentication or execution.
The static import graph must be checked independently against the runtime.
"""
from dataclasses import dataclass, field
import json
from math import ceil
from time import monotonic

from .dependency_evidence import (DependencyEvidenceInspection, MAX_RECORDS,
                                  inspect_dependency_evidence)
from .dependency_files import DependencyFileInspection, MAX_BYTES, inspect_dependency_files


@dataclass(frozen=True, slots=True)
class DependencyBindingInspection:
    evidence: DependencyEvidenceInspection
    measurement: DependencyFileInspection
    bindings: tuple[tuple[str, str, str], ...]
    loader_verified: bool = field(default=False, init=False)
    os_build_verified: bool = field(default=False, init=False)
    execution_authority: bool = field(default=False, init=False)
    external_authority: bool = field(default=False, init=False)


def inspect_dependency_binding(directory, policy, *, expected_sha256, runtime_sha256,
                               model_manifest_sha256, revision, windows_build, records,
                               byte_budget, timeout_seconds, approved=None, halt_check=None):
    """Derive unique file pins only from the same validated immutable record bytes.

    Conflicting aliases fail before filesystem access. A shared cooperative deadline
    includes record verification, pin derivation and both file measurement passes.
    The directory is chosen by the owner, not by evidence or a model. This measures
    explicitly selected copies, not necessarily files the Windows loader would use.
    """
    if (type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 1800 or
            type(byte_budget) is not int or not 1 <= byte_budget <= MAX_BYTES):
        raise ValueError('DEPENDENCY_BINDING_BUDGET')
    deadline = monotonic() + timeout_seconds

    def check():
        try:
            allowed = approved is True and halt_check() is False
        except Exception:
            allowed = False
        if not allowed:
            raise PermissionError('DEPENDENCY_BINDING_NOT_AUTHORIZED')
        if monotonic() >= deadline:
            raise TimeoutError('DEPENDENCY_BINDING_TIMEOUT')

    def child_halt():
        check()
        return False

    check()
    if type(records) is not dict or len(records) > MAX_RECORDS:
        raise ValueError('DEPENDENCY_BINDING_RECORDS')
    snapshot = records.copy()
    evidence = inspect_dependency_evidence(policy, expected_sha256=expected_sha256,
        runtime_sha256=runtime_sha256, model_manifest_sha256=model_manifest_sha256,
        revision=revision, windows_build=windows_build, records=snapshot,
        approved=True, halt_check=child_halt)
    check()
    pins = {}
    bindings = []
    for name, raw in sorted(snapshot.items()):
        check()
        # The exact immutable bytes already passed strict JSON and scope validation.
        value = json.loads(raw)
        resolved, pin = value['resolved_name'], value['resolved_sha256']
        if resolved in pins and pins[resolved] != pin:
            raise ValueError('DEPENDENCY_BINDING_CONFLICT')
        pins[resolved] = pin
        bindings.append((name, resolved, pin))
    check()
    remaining = ceil(deadline - monotonic())
    if remaining < 1:
        raise TimeoutError('DEPENDENCY_BINDING_TIMEOUT')
    measurement = inspect_dependency_files(directory, pins, byte_budget=byte_budget,
        timeout_seconds=remaining, approved=True, halt_check=child_halt)
    check()
    if measurement.files != tuple(sorted(pins.items())) or measurement.file_count != len(pins):
        raise ValueError('DEPENDENCY_BINDING_MEASUREMENT_SCOPE')
    return DependencyBindingInspection(evidence, measurement, tuple(bindings))
