"""Owner-side composite inspection for one declared CPU reasoning workload.

No execution, model loading, resource reservation or authority. Child inspections
are not an atomic snapshot; evidence authenticity and loader behavior remain
unverified. The owner controls local directories, pins and report callback.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
from math import ceil
import json
from pathlib import Path
from time import monotonic

from .model_pack import PackInspection, inspect_pack
from .runtime_bundle import RuntimeInspection, inspect_runtime
from .dependency_review import DependencyReview, review_dependencies
from .dependency_evidence import DependencyEvidenceInspection
from .dependency_binding import DependencyBindingInspection, inspect_dependency_binding
from .hardware_capacity import CapacityAssessment, assess_capacity
from .windows_build import WindowsBuildObservation, inspect_windows_build


@dataclass(frozen=True, slots=True)
class OperatorInspection:
    pack: PackInspection
    runtime: RuntimeInspection
    dependency_review: DependencyReview
    dependency_evidence: DependencyEvidenceInspection
    dependency_binding: DependencyBindingInspection
    capacity: CapacityAssessment
    windows_build_observation: WindowsBuildObservation
    requirements_pin: str
    state: str
    launch_ready: bool = field(default=False, init=False)
    execution_authority: bool = field(default=False, init=False)
    external_authority: bool = field(default=False, init=False)


def _pin(raw, expected, limit):
    if (type(raw) is not bytes or not 1 <= len(raw) <= limit or
            type(expected) is not str or sha256(raw).hexdigest() != expected):
        raise ValueError('OPERATOR_PREFLIGHT_PIN')


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError('OPERATOR_PREFLIGHT_DUPLICATE')
        result[key] = value
    return result


def _requirements(raw, model_pin, runtime_pin):
    try:
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=_pairs)
    except (ValueError, RecursionError):
        raise ValueError('OPERATOR_PREFLIGHT_REQUIREMENTS') from None
    if (type(value) is not dict or set(value) != {'manifest_sha256', 'runtime_sha256',
            'compute', 'cpu_threads', 'ram_mib', 'disk_mib', 'vram_mib'} or
            value['manifest_sha256'] != model_pin or value['runtime_sha256'] != runtime_pin or
            value['compute'] != 'cpu' or type(value['vram_mib']) is not int or value['vram_mib'] != 0 or
            any(type(value[key]) is not int or not 1 <= value[key] <= limit for key, limit in
                (('cpu_threads', 4096), ('ram_mib', 16*1024**2), ('disk_mib', 16*1024**2)))):
        raise ValueError('OPERATOR_PREFLIGHT_REQUIREMENTS')
    return value


def inspect_operator(*, model_directory, runtime_directory, model_manifest, model_pin,
                     runtime_manifest, runtime_pin, dependency_policy, dependency_pin,
                     windows_build, evidence_records, dependency_directory, dependency_budget,
                     requirements_raw, requirements_pin,
                     host_report, model_budget,
                     runtime_budget, timeout_seconds, approved=None, halt_check=None):
    """Run all read-only checks in order, with one cooperative time budget.

    host_report is trusted owner-side code returning recent report bytes, called
    once after expensive file inspection. No callback or input from model output.
    Windows build is an owner-supplied expectation, checked against two stable
    local observations before file inspection and again before returning.
    Evidence records remain mandatory owner-supplied declarations.
    The dependency directory is an owner-selected local root; its measured files
    need not be the files the OS loader would resolve. No OS attestation.
    Even a FIT_ESTIMATE cannot authorize execution. Blocking IO or a blocking
    report callback is not forcibly interrupted; containment is a separate gate.
    """
    if (type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 1800 or
            type(model_budget) is not int or not 1 <= model_budget <= 256*1024**3 or
            type(runtime_budget) is not int or not 1 <= runtime_budget <= 8*1024**3 or
            type(dependency_budget) is not int or not 1 <= dependency_budget <= 8*1024**3):
        raise ValueError('OPERATOR_PREFLIGHT_BUDGET')
    deadline = monotonic() + timeout_seconds

    def stopped():
        try:
            return approved is not True or halt_check() is not False
        except Exception:
            return True

    def check():
        if stopped():
            raise PermissionError('OPERATOR_PREFLIGHT_NOT_AUTHORIZED')
        if monotonic() >= deadline:
            raise TimeoutError('OPERATOR_PREFLIGHT_TIMEOUT')

    def child_halt():
        return stopped() or monotonic() >= deadline

    def remaining():
        check()
        seconds = ceil(deadline - monotonic())
        if seconds < 1:
            raise TimeoutError('OPERATOR_PREFLIGHT_TIMEOUT')
        return seconds

    check()
    for raw, pin, limit in ((model_manifest, model_pin, 32768),
                            (runtime_manifest, runtime_pin, 32768),
                            (dependency_policy, dependency_pin, 65536),
                            (requirements_raw, requirements_pin, 4096)):
        _pin(raw, pin, limit)
    requirements = _requirements(requirements_raw, model_pin, runtime_pin)
    for directory in (model_directory, runtime_directory, dependency_directory):
        path = Path(directory)
        if not path.is_absolute() or str(path).startswith(('//', '\\\\')):
            raise ValueError('OPERATOR_PREFLIGHT_LOCAL_DIRECTORY')
    if not callable(host_report):
        raise ValueError('OPERATOR_PREFLIGHT_REPORT_CALLBACK')
    common = dict(approved=True, halt_check=child_halt)
    initial_build = inspect_windows_build(windows_build, **common)
    check()
    pack = inspect_pack(model_directory, model_manifest, expected_sha256=model_pin,
                        byte_budget=model_budget, timeout_seconds=remaining(), **common)
    check()
    if (pack.manifest_sha256, pack.capability, pack.backend, pack.file_count) != (
            model_pin, 'reasoning', 'llama_cpp', 1):
        raise ValueError('OPERATOR_PREFLIGHT_MODEL_SCOPE')
    runtime = inspect_runtime(runtime_directory, runtime_manifest, expected_sha256=runtime_pin,
                              model_manifest_sha256=model_pin, byte_budget=runtime_budget,
                              timeout_seconds=remaining(), **common)
    check()
    if (runtime.runtime_sha256, runtime.model_manifest_sha256, runtime.platform) != (
            runtime_pin, model_pin, 'windows-x64'):
        raise ValueError('OPERATOR_PREFLIGHT_RUNTIME_SCOPE')
    review = review_dependencies(dependency_policy, expected_sha256=dependency_pin,
        runtime_sha256=runtime.runtime_sha256, model_manifest_sha256=pack.manifest_sha256,
        revision=runtime.revision, platform=runtime.platform, static_imports=runtime.static_imports,
        unbundled_imports=runtime.unbundled_imports, **common)
    check()
    if (review.policy_sha256, review.runtime_sha256, review.model_manifest_sha256) != (
            dependency_pin, runtime_pin, model_pin):
        raise ValueError('OPERATOR_PREFLIGHT_REVIEW_SCOPE')
    binding = inspect_dependency_binding(dependency_directory, dependency_policy,
        expected_sha256=dependency_pin, runtime_sha256=runtime.runtime_sha256,
        model_manifest_sha256=pack.manifest_sha256, revision=runtime.revision,
        windows_build=windows_build, records=evidence_records, byte_budget=dependency_budget,
        timeout_seconds=remaining(), **common)
    check()
    evidence = binding.evidence
    if (evidence.policy_sha256, evidence.runtime_sha256, evidence.model_manifest_sha256,
            evidence.revision, evidence.windows_build, evidence.record_count) != (
            dependency_pin, runtime_pin, model_pin, runtime.revision, windows_build,
            review.external_count):
        raise ValueError('OPERATOR_PREFLIGHT_EVIDENCE_SCOPE')
    if tuple(name for name, _, _ in binding.bindings) != runtime.unbundled_imports:
        raise ValueError('OPERATOR_PREFLIGHT_BINDING_SCOPE')
    raw = host_report()
    check()
    capacity = assess_capacity(raw, pack, requirements, now=datetime.now(timezone.utc), **common)
    check()
    if (capacity.manifest_sha256, capacity.runtime_sha256) != (model_pin, runtime_pin):
        raise ValueError('OPERATOR_PREFLIGHT_CAPACITY_SCOPE')
    final_build = inspect_windows_build(windows_build, **common)
    check()
    if initial_build != final_build or final_build.windows_build != evidence.windows_build:
        raise ValueError('OPERATOR_PREFLIGHT_WINDOWS_BUILD_SCOPE')
    return OperatorInspection(pack, runtime, review, evidence, binding, capacity,
                              final_build, requirements_pin, capacity.state)
