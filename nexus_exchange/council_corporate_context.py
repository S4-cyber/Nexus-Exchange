"""Read-only corporate history beside an exact saved Council scenario."""
from copy import deepcopy
import re
from datetime import datetime

from .advisory_current_scope import _compare_scope, _stamp
from .atlas_candidate_attachment import CandidateAttachment
from .atlas_sec_correlation import CorrelatedSecMetadata
from .atlas_sec_provider import SecProviderReview
from .cf_compiled_scope import CfCompiledScope
from .context_packet import build_packet
from .council_audit import validate_snapshot
from .local_advisory import _digest, _json, MAX_REQUEST_BYTES


def _hash(value):
    return type(value) is str and re.fullmatch('[0-9a-f]{64}', value) is not None


def _holds(values):
    return (type(values) is tuple and 1 <= len(values) <= 256
            and all(type(v) is str and re.fullmatch('[A-Z0-9_]{1,96}', v) for v in values)
            and tuple(sorted(set(values))) == values)


def _project(attachment, link, snapshot):
    if type(attachment) is not CandidateAttachment or type(link) is not CfCompiledScope:
        raise ValueError('corporate context requires exact local review objects')
    result = attachment.correlation
    if type(result) is not CorrelatedSecMetadata or type(result.metadata) is not SecProviderReview:
        raise ValueError('corporate context invalid metadata')
    meta = result.metadata
    context = snapshot['context']
    if (attachment.scope_kind != 'compiled-opportunity-archive'
            or attachment.historical_only is not True or link.historical_only is not True
            or attachment.external_authority is not False or link.source != 'uk_contracts'
            or any(getattr(link, k) is not False for k in ('independently_verified', 'external_authority', 'used_for_scoring'))
            or any(getattr(result, k) is not False for k in ('eligible_for_review', 'independently_verified', 'external_authority', 'contact_permission'))
            or any(getattr(meta, k) is not False for k in ('authenticated_origin', 'independently_verified', 'identity_verified', 'external_authority', 'eligible_for_review', 'contact_permission'))
            or type(meta.requests) is not int or meta.requests != 1
            or (context['source'], context['lead_key'], context['observation_sha256']) != (link.source, link.scout_key, link.scout_sha256)
            or (attachment.release_key, meta.opportunity_key, meta.observation_sha256, meta.manifest_sha256) != (link.release_key, link.compiled_key, link.compiled_sha256, link.manifest_sha256)
            or not all(_hash(v) for v in (attachment.declaration_sha256, link.release_key, link.scout_key, link.scout_sha256, link.compiled_key, link.compiled_sha256, link.manifest_sha256, result.buyer_key, result.supplier_key, meta.organization_key, meta.response_sha256))
            or not ((meta.role == 'buyer' and meta.organization_key == result.buyer_key) or (meta.role == 'supplier' and meta.organization_key == result.supplier_key))
            or type(meta.source_url) is not str
            or re.fullmatch(r'https://data[.]sec[.]gov/submissions/CIK[0-9]{10}[.]json', meta.source_url) is None
            or meta.source_url.endswith('CIK0000000000.json')
            or type(meta.retrieved_at) is not datetime or meta.retrieved_at.utcoffset() is None
            or not (_holds(link.holds) and _holds(result.holds) and _holds(meta.holds))
            or not set(meta.holds) <= set(result.holds)
            or 'CROSS_STORE_LINK_NOT_SCORING_EVIDENCE' not in link.holds
            or 'HISTORICAL_CORPORATE_METADATA_ONLY' not in result.holds
            or meta.retrieved_at > _stamp(snapshot['evaluated_at'])):
        raise ValueError('corporate context scope, holds or authority changed')
    return dict(scout_key=link.scout_key, scout_sha256=link.scout_sha256,
                compiled_key=link.compiled_key, compiled_sha256=link.compiled_sha256,
                manifest_sha256=link.manifest_sha256, release_key=link.release_key,
                declaration_sha256=attachment.declaration_sha256, buyer_key=result.buyer_key,
                supplier_key=result.supplier_key, organization_key=meta.organization_key,
                role=meta.role, source_url=meta.source_url, response_sha256=meta.response_sha256,
                retrieved_at=meta.retrieved_at.isoformat(), provider_holds=list(meta.holds),
                linkage_holds=list(link.holds), corporate_holds=list(result.holds))


def build_council_corporate_context(plan_id, *, confirmed, inspect, review_attachment,
                                    review_link, permit, clock):
    """Trusted owner callbacks must freshly re-run local attachment and linkage.

    Both are read-only, no provider call or retry. Two reads reject observed drift;
    this is not an atomic cross-database snapshot or independent authentication.
    """
    if confirmed is not True:
        raise PermissionError('explicit corporate history consent required')
    if not _hash(plan_id):
        raise ValueError('invalid saved plan identity')
    permit()
    before = validate_snapshot(deepcopy(inspect()))
    if before['plan_id'] != plan_id or before['context']['source'] != 'uk_contracts':
        raise ValueError('corporate context outside supported saved plan')

    def recall(snapshot):
        permit()
        link = review_link()
        permit()
        attachment = review_attachment()
        permit()
        return _project(attachment, link, snapshot)

    first = recall(before)
    current = validate_snapshot(deepcopy(inspect()))
    scope = _compare_scope(before, current, created=_stamp(before['evaluated_at']), now=clock())
    if _json(first) != _json(recall(current)):
        raise ValueError('corporate context changed during review')
    permit()
    # The second archive recall may overlap a saved-plan update. Inspect again
    # after both recalls and publish only the final independently read scope.
    final = validate_snapshot(deepcopy(inspect()))
    now = clock()
    if (_compare_scope(current, final, created=_stamp(current['evaluated_at']), now=now) != scope
            or _compare_scope(before, final, created=_stamp(before['evaluated_at']), now=now) != scope):
        raise ValueError('corporate context time changed')
    packet = build_packet(final, 'evidence', halted=False)
    payload = dict(format='nexus-council-corporate-context-v1', plan_id=plan_id,
                   current_scope_sha256=scope, council=packet, corporate=first,
                   history_used_for_scoring=False, current_decision=False,
                   independently_verified=False, external_authority=False,
                   dispatch_enabled=False, execution_eligible=False, release_eligible=False)
    result = dict(payload, context_sha256=_digest(payload))
    if len(_json(result).encode('ascii')) > MAX_REQUEST_BYTES:
        raise ValueError('corporate context exceeds byte budget')
    permit()
    return result
