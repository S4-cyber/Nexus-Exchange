"""Local hardware estimates for owner-reviewed model packs, not launch authority.

No driver, shell, model, network or download is invoked. Reports are transient
owner-side observations, not authenticated hardware or resource reservations.
Only a later isolated worker can prove backend support and current capacity.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import stat

from .model_pack import PackInspection

MIB = 1024**2
MAX_REPORT_BYTES = 16384
MAX_CSV_BYTES = 4096
MAX_GPUS = 16
MAX_CANDIDATES = 16
MAX_MIB = 16 * 1024**2
MAX_CPUS = 4096
MAX_AGE = timedelta(seconds=120)
RAM_RESERVE_MIB = 2048
DISK_RESERVE_MIB = 1024
VRAM_RESERVE_MIB = 512
_HASH = re.compile(r'[0-9a-f]{64}')
_GPU_BACKENDS = ('cuda', 'rocm', 'metal', 'vulkan')
_REPORT_FIELDS = {'schema', 'captured_at', 'logical_cpus', 'ram_total_mib',
                  'ram_free_mib', 'disk_free_mib', 'accelerators'}
_REQUIREMENT_FIELDS = {'manifest_sha256', 'runtime_sha256', 'compute',
                       'cpu_threads', 'ram_mib', 'vram_mib', 'disk_mib'}


@dataclass(frozen=True, slots=True)
class Accelerator:
    slot: int
    backend: str
    total_mib: int
    free_mib: int


@dataclass(frozen=True, slots=True)
class HostCapacity:
    captured_at: datetime
    logical_cpus: int | None
    ram_total_mib: int | None
    ram_free_mib: int | None
    disk_free_mib: int | None
    accelerators: tuple[Accelerator, ...] | None


@dataclass(frozen=True, slots=True)
class CapacityAssessment:
    manifest_sha256: str
    runtime_sha256: str
    report_sha256: str
    requirements_sha256: str
    state: str
    reasons: tuple[str, ...]
    gpu_slot: int | None
    hardware_verified: bool = field(default=False, init=False)
    execution_authority: bool = field(default=False, init=False)
    external_authority: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True)
class CapacitySelection:
    selected_index: int | None
    assessments: tuple[CapacityAssessment, ...]
    execution_authority: bool = field(default=False, init=False)
    external_authority: bool = field(default=False, init=False)


def _json(value):
    return json.dumps(value, sort_keys=True, allow_nan=False,
                      separators=(',', ':')).encode('utf-8')


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError('HARDWARE_DUPLICATE_FIELD')
        result[key] = value
    return result


def _constant(_value):
    raise ValueError('HARDWARE_INVALID_VALUE')


def _utc(value):
    if type(value) is not datetime or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('HARDWARE_INVALID_CLOCK')
    try:
        return value.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise ValueError('HARDWARE_INVALID_CLOCK') from None


def _integer(value, minimum, maximum, *, optional=False):
    if optional and value is None:
        return value
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError('HARDWARE_INVALID_QUANTITY')
    return value


def _digest(value):
    if type(value) is not str or not _HASH.fullmatch(value):
        raise ValueError('HARDWARE_INVALID_PIN')
    return value


def _guard(approved, halt_check):
    try:
        permitted = approved is True and halt_check() is False
    except Exception:
        permitted = False
    if not permitted:
        raise PermissionError('HARDWARE_NOT_AUTHORIZED')


def _cards(value):
    if value is None:
        return None
    if type(value) is not list or len(value) > MAX_GPUS:
        raise ValueError('HARDWARE_INVALID_ACCELERATORS')
    cards = []
    slots = set()
    for card in value:
        if type(card) is not dict or set(card) != {'slot', 'backend', 'total_mib', 'free_mib'}:
            raise ValueError('HARDWARE_INVALID_ACCELERATOR')
        slot = _integer(card['slot'], 0, 31)
        backend = card['backend']
        if slot in slots or type(backend) is not str or backend not in _GPU_BACKENDS:
            raise ValueError('HARDWARE_INVALID_ACCELERATOR')
        total = _integer(card['total_mib'], 1, MAX_MIB)
        free = _integer(card['free_mib'], 0, total)
        cards.append(Accelerator(slot, backend, total, free))
        slots.add(slot)
    return tuple(sorted(cards, key=lambda card: card.slot))


def parse_host_report(raw, *, now):
    """Strict, recent JSON report. Null distinguishes unknown from absent."""
    now = _utc(now)
    if type(raw) is not bytes or not 1 <= len(raw) <= MAX_REPORT_BYTES:
        raise ValueError('HARDWARE_REPORT_SIZE')
    try:
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=_pairs,
                          parse_constant=_constant)
    except (ValueError, RecursionError):
        raise ValueError('HARDWARE_INVALID_REPORT') from None
    if (type(data) is not dict or set(data) != _REPORT_FIELDS or
            type(data['schema']) is not int or data['schema'] != 1 or
            type(data['captured_at']) is not str or len(data['captured_at']) > 40):
        raise ValueError('HARDWARE_INVALID_REPORT')
    try:
        captured = _utc(datetime.fromisoformat(data['captured_at']))
    except (ValueError, OverflowError):
        raise ValueError('HARDWARE_INVALID_TIMESTAMP') from None
    if captured > now or now - captured > MAX_AGE:
        raise ValueError('HARDWARE_REPORT_STALE_OR_FUTURE')
    cpus = _integer(data['logical_cpus'], 1, MAX_CPUS, optional=True)
    total = _integer(data['ram_total_mib'], 1, MAX_MIB, optional=True)
    free = _integer(data['ram_free_mib'], 0, MAX_MIB, optional=True)
    if (total is None) != (free is None) or (total is not None and free > total):
        raise ValueError('HARDWARE_INVALID_MEMORY')
    disk = _integer(data['disk_free_mib'], 0, MAX_MIB, optional=True)
    return HostCapacity(captured, cpus, total, free, disk, _cards(data['accelerators']))


def parse_nvidia_csv(raw):
    """Read owner-supplied index,memory.total,memory.free CSV, in MiB.

    Does not invoke nvidia-smi or prove the report came from that program.
    """
    if type(raw) is not bytes or not 1 <= len(raw) <= MAX_CSV_BYTES:
        raise ValueError('HARDWARE_GPU_REPORT_SIZE')
    try:
        lines = raw.decode('ascii').strip().splitlines()
    except UnicodeError:
        raise ValueError('HARDWARE_GPU_REPORT_INVALID') from None
    if not 1 <= len(lines) <= MAX_GPUS:
        raise ValueError('HARDWARE_GPU_REPORT_INVALID')
    data = []
    for line in lines:
        parts = [part.strip() for part in line.split(',')]
        if len(parts) != 3 or any(not re.fullmatch(r'[0-9]{1,11}', part) for part in parts):
            raise ValueError('HARDWARE_GPU_REPORT_INVALID')
        slot, total, free = map(int, parts)
        data.append(dict(slot=slot, backend='cuda', total_mib=total, free_mib=free))
    return [dict(slot=card.slot, backend=card.backend, total_mib=card.total_mib,
                 free_mib=card.free_mib) for card in _cards(data)]


def _memory_mib():
    # Portable POSIX observation. Windows has no stdlib sysconf RAM API.
    # May describe the host rather than a container's enforceable limit.
    try:
        page = os.sysconf('SC_PAGE_SIZE')
        total = os.sysconf('SC_PHYS_PAGES')
        free = os.sysconf('SC_AVPHYS_PAGES')
        if page <= 0 or total <= 0 or not 0 <= free <= total:
            return None, None
        return total * page // MIB, free * page // MIB
    except (AttributeError, OSError, ValueError):
        return None, None


def collect_host_report(directory, *, now, approved=None, halt_check=None):
    """Measure basic host resources without shell, drivers or identifiers.

    The directory is an explicitly selected owner-controlled local volume.
    No directory creation. RAM stays unknown where sysconf is unavailable;
    accelerator capacity must be supplied separately by an approved collector.
    """
    _guard(approved, halt_check)
    now = _utc(now)
    root = Path(directory)
    if not root.is_absolute() or str(root).startswith(('//', '\\\\')):
        raise ValueError('HARDWARE_LOCAL_DIRECTORY_REQUIRED')
    info = root.lstat()
    if (not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) &
            getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)):
        raise ValueError('HARDWARE_LOCAL_DIRECTORY_REQUIRED')
    _guard(approved, halt_check)
    cpus = os.cpu_count()
    total, free = _memory_mib()
    _guard(approved, halt_check)
    disk = shutil.disk_usage(root).free // MIB
    _guard(approved, halt_check)
    raw = _json(dict(schema=1, captured_at=now.isoformat(), logical_cpus=cpus,
                     ram_total_mib=total, ram_free_mib=free, disk_free_mib=disk,
                     accelerators=None))
    parse_host_report(raw, now=now)
    _guard(approved, halt_check)
    return raw


def _requirements(pack, req):
    # PackInspection is a typed advisory receipt, not a security token.
    if (type(pack) is not PackInspection or pack.execution_authority is not False or
            pack.external_authority is not False or pack.model_validated is not False or
            type(req) is not dict or set(req) != _REQUIREMENT_FIELDS):
        raise ValueError('HARDWARE_INVALID_REQUIREMENTS')
    _digest(pack.manifest_sha256)
    if _digest(req['manifest_sha256']) != pack.manifest_sha256:
        raise ValueError('HARDWARE_MANIFEST_MISMATCH')
    _digest(req['runtime_sha256'])
    compute = req['compute']
    if type(compute) is not str or compute not in ('cpu', *_GPU_BACKENDS):
        raise ValueError('HARDWARE_INVALID_COMPUTE')
    _integer(req['cpu_threads'], 1, MAX_CPUS)
    _integer(req['ram_mib'], 1, MAX_MIB)
    _integer(req['disk_mib'], 1, MAX_MIB)
    _integer(req['vram_mib'], 0 if compute == 'cpu' else 1,
             0 if compute == 'cpu' else MAX_MIB)
    return req.copy()


def assess_capacity(raw, pack, requirements, *, now, approved=None, halt_check=None):
    """Evaluate one reviewed workload estimate; never reserve or launch it.

    Requirements include incremental scratch/output disk, host RAM and one
    accelerator's free dedicated memory. Installed model bytes are not counted
    as scratch; runtime estimates must include context and staging overhead.
    """
    _guard(approved, halt_check)
    req = _requirements(pack, requirements)
    host = parse_host_report(raw, now=now)
    unknown = []
    insufficient = []
    for label, available, needed in (
        ('CPU', host.logical_cpus, req['cpu_threads']),
        ('RAM', host.ram_free_mib, req['ram_mib'] + RAM_RESERVE_MIB),
        ('DISK', host.disk_free_mib, req['disk_mib'] + DISK_RESERVE_MIB),
    ):
        if available is None:
            unknown.append(label + '_UNKNOWN')
        elif available < needed:
            insufficient.append(label + '_INSUFFICIENT')
    gpu_slot = None
    if req['compute'] != 'cpu':
        if host.accelerators is None:
            unknown.append('GPU_UNKNOWN')
        else:
            compatible = [card for card in host.accelerators if card.backend == req['compute']
                          and card.free_mib >= req['vram_mib'] + VRAM_RESERVE_MIB]
            if not compatible:
                insufficient.append('GPU_INSUFFICIENT')
            else:
                gpu_slot = min(compatible, key=lambda card: (-card.free_mib, card.slot)).slot
    state = 'INSUFFICIENT' if insufficient else ('UNKNOWN' if unknown else 'FIT_ESTIMATE')
    result = CapacityAssessment(pack.manifest_sha256, req['runtime_sha256'],
        sha256(raw).hexdigest(), sha256(_json(req)).hexdigest(), state,
        tuple(insufficient + unknown), gpu_slot if state == 'FIT_ESTIMATE' else None)
    _guard(approved, halt_check)
    return result


def choose_capacity(raw, candidates, *, now, approved=None, halt_check=None):
    """Return first fitting estimate in trusted preference order, not a job.

    Validate every bounded candidate, including those after the selected one.
    Never promote an unknown or insufficient estimate to a fit.
    """
    _guard(approved, halt_check)
    if type(candidates) not in (list, tuple) or not 1 <= len(candidates) <= MAX_CANDIDATES:
        raise ValueError('HARDWARE_INVALID_CANDIDATES')
    assessments = []
    for pair in candidates:
        if type(pair) not in (list, tuple) or len(pair) != 2:
            raise ValueError('HARDWARE_INVALID_CANDIDATES')
        assessments.append(assess_capacity(raw, pair[0], pair[1], now=now,
            approved=approved, halt_check=halt_check))
    selected = next((i for i, row in enumerate(assessments) if row.state == 'FIT_ESTIMATE'), None)
    _guard(approved, halt_check)
    return CapacitySelection(selected, tuple(assessments))
