"""Owner-selected historical reference files, not coverage or removal authority."""
import json
from pathlib import Path

from .deliverable_files import read_selected_json
from .governor import Action, decide
from .local_import import _pairs, _constant, _integer, _decimal
from .opportunity_archive import OpportunityArchive
from .scenario_import import (FORMAT, PINNED_FORMAT, PARTY_PINNED_FORMAT,
                              FULL_PINNED_FORMAT, MAX_BYTES,
                              inspect_mixed_scenario_references)


def inspect_scenario_files(paths, archive_path, *, halted=None, halt_check=None):
    """Read only the selected trusted local JSON files; never scan directories."""
    def check():
        live = halt_check() if callable(halt_check) else False if halt_check is None else None
        if not decide(Action.RESEARCH_LOCAL, halted=halted).allowed or live is not False:
            raise PermissionError('HALTED_OR_UNKNOWN')

    check()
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
