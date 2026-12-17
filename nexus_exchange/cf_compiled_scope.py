"""Historical Contracts Finder cross-store linkage; never a scoring input."""
from dataclasses import dataclass, field
from datetime import datetime
from hashlib import sha256
import re

from .cf_search import notice_url
from .lead_store import LeadStore
from .local_import import MAX_BYTES, _parse_manifest
from .ocds_adapter import map_active_tender
from .ocds_snapshots import select_snapshots
from .opportunity_archive import OpportunityArchive
from .scout import _opportunity_key, _timestamp

PUBLISHER = 'contractsfinder.service.gov.uk'
SOURCE = 'uk_contracts'
_REQUIRED = {'CASH_EXPOSURE_UNKNOWN', 'OWNER_APPROVAL_REQUIRED',
             'HISTORICAL_OBSERVATION_REVALIDATION_REQUIRED'}
_CONFLICTS = {'OBSERVATION_IN_FUTURE', 'UK_PROCESS_IDENTITY_CONFLICT_IN_ARCHIVE',
              'UK_RELEASE_STATUS_CONFLICT_IN_ARCHIVE', 'LATER_UK_EVENT_IN_ARCHIVE',
              'AMBIGUOUS_UK_EVENT_IN_ARCHIVE'}


@dataclass(frozen=True, slots=True)
class CfCompiledScope:
    scout_key: str
    scout_sha256: str
    compiled_key: str
    compiled_sha256: str
    manifest_sha256: str
    release_key: str
    holds: tuple[str, ...]
    source: str = field(default=SOURCE, init=False)
    historical_only: bool = field(default=True, init=False)
    independently_verified: bool = field(default=False, init=False)
    external_authority: bool = field(default=False, init=False)
    used_for_scoring: bool = field(default=False, init=False)


def _digest(value):
    return type(value) is str and re.fullmatch('[0-9a-f]{64}', value) is not None


def link_cf_compiled_scope(*, raw, manifest_sha256, scout_key, scout_sha256,
                           compiled_key, compiled_sha256, lead_store, archive,
                           now, confirmed=None, halt_check):
    """Re-read exact local records; match declared release ID and shared fields.

    Trusted owner session only. Separate digests are not interchangeable. This
    is not a distributed transaction, authentication, or proof of compilation.
    No writes, network, retry, score changes or commercial permissions.
    """
    def permit():
        if confirmed is not True or not callable(halt_check) or halt_check() is not False:
            raise PermissionError('CF_SCOPE_LINK_DENIED')

    permit()
    if (type(lead_store) is not LeadStore or type(archive) is not OpportunityArchive
            or type(now) is not datetime or now.utcoffset() is None
            or not all(_digest(v) for v in (manifest_sha256, scout_key, scout_sha256,
                                           compiled_key, compiled_sha256))
            or type(raw) is not bytes or len(raw) > MAX_BYTES
            or sha256(raw).hexdigest() != manifest_sha256):
        raise ValueError('CF_SCOPE_LINK_INVALID')
    publisher, url, retrieved, releases = _parse_manifest(raw, now)
    if publisher != PUBLISHER:
        raise ValueError('CF_SCOPE_LINK_PUBLISHER')
    matches = [r for r in select_snapshots(publisher, releases)
               if _opportunity_key(SOURCE, r['id']) == scout_key]
    if len(matches) != 1:
        raise ValueError('CF_SCOPE_LINK_RELEASE')
    release = matches[0]
    if (notice_url(release['id']) != url
            or re.fullmatch(r'ocds-b5fd17-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',
                            release['ocid']) is None):
        raise ValueError('CF_SCOPE_LINK_RELEASE')
    item = map_active_tender(publisher, release, url, retrieved.isoformat())
    if item.opportunity.key != compiled_key:
        raise ValueError('CF_SCOPE_LINK_COMPILED_KEY')

    def read_scout():
        result = lead_store.browse(now=now, source=SOURCE, lead_key=scout_key,
                                   limit=1, halted=False)
        rows = result['leads']
        if len(rows) != 1:
            raise ValueError('CF_SCOPE_LINK_SCOUT_MISSING')
        row = rows[0]
        if (row.get('format') != 'nexus-cf-research-v1' or row.get('source') != SOURCE
                or row.get('key') != scout_key or row.get('observation_sha256') != scout_sha256
                or row.get('notice_id') != release['id'] or row.get('ocid') != release['ocid']
                or row.get('source_url') != url or row.get('title') != item.opportunity.title
                or _timestamp(row.get('release_date')) != item.published_at
                or _timestamp(row.get('deadline')) != item.opportunity.deadline
                or not item.published_at <= _timestamp(row.get('retrieved_at')) <= now
                or row.get('research_candidate') is not False
                or row.get('execution_eligible') is not False
                or row.get('external_authority') is not False or row.get('cash_exposure') is not None):
            raise ValueError('CF_SCOPE_LINK_SCOUT_CHANGED')
        holds = row.get('blockers')
        if (type(holds) is not list or not 1 <= len(holds) <= 96
                or any(type(v) is not str or not re.fullmatch('[A-Z][A-Z0-9_]{0,95}', v) for v in holds)
                or len(set(holds)) != len(holds) or not _REQUIRED <= set(holds)
                or _CONFLICTS.intersection(holds)):
            raise ValueError('CF_SCOPE_LINK_SCOUT_HOLDS')
        return tuple(holds)

    holds = read_scout()
    permit()
    if archive.match_latest_observation(item, now=now) != compiled_sha256:
        raise ValueError('CF_SCOPE_LINK_COMPILED_CHANGED')
    permit()
    if read_scout() != holds:
        raise ValueError('CF_SCOPE_LINK_SCOUT_CHANGED')
    permit()
    if archive.match_latest_observation(item, now=now) != compiled_sha256:
        raise ValueError('CF_SCOPE_LINK_COMPILED_CHANGED')
    permit()
    return CfCompiledScope(scout_key, scout_sha256, compiled_key, compiled_sha256,
        manifest_sha256, item.release_key, tuple(sorted(set(holds) | {
            'SAME_DECLARED_RELEASE_ID_ONLY', 'COMPILED_CONTENT_NOT_INDEPENDENTLY_AUTHENTICATED',
            'CROSS_STORE_LINK_NOT_SCORING_EVIDENCE'})))
