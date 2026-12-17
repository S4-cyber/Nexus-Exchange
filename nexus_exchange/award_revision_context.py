"""Read-only award revision context for an exact owner-selected Council plan."""
from copy import deepcopy

from .advisory_current_scope import _compare_scope, _stamp
from .council_audit import validate_snapshot
from .scout import _opportunity_key
from .usaspending_history import _AWARD, _HASH, compare_retained_observations
from .usaspending_transactions import _digest, _identifier


def build_award_revision_context(plan_id, award_id, *, confirmed=None, inspect,
                                 read_history, permit, clock):
    """Bind historical comparison to a stable local Council scope, not scoring.

    The callbacks must belong to the cooperating runtime owner. Pins show
    local consistency, not provider authenticity or authenticated consent.
    No retry, ledger mutation, model request or external action is performed.
    """
    if confirmed is not True:
        raise PermissionError('explicit award revision context consent required')
    _identifier(plan_id, _HASH)
    _identifier(award_id, _AWARD)
    permit()
    before = validate_snapshot(deepcopy(inspect()))
    if (before['plan_id'] != plan_id or before['context']['source'] != 'usaspending'
            or before['context']['lead_key'] != _opportunity_key('usaspending', award_id)):
        raise ValueError('award outside selected Council plan')
    permit()
    view = deepcopy(read_history(award_id=award_id, confirmed=True))
    comparison = compare_retained_observations(view, award_id=award_id)
    if comparison is None:
        raise ValueError('two retained award observations required')
    if _stamp(comparison['latest_retrieved_at']) > _stamp(before['evaluated_at']):
        raise ValueError('history postdates initial Council inspection')
    history_sha256 = _digest(view)
    permit()
    current = validate_snapshot(deepcopy(inspect()))
    scope = _compare_scope(before, current, created=_stamp(before['evaluated_at']), now=clock())
    permit()
    fresh = read_history(award_id=award_id, confirmed=True)
    if (compare_retained_observations(fresh, award_id=award_id) != comparison
            or _digest(fresh) != history_sha256):
        raise ValueError('retained award history changed during Council review')
    payload = dict(format='nexus-council-award-revision-context-v1', plan_id=plan_id,
                   original_snapshot_sha256=before['snapshot_sha256'],
                   current_snapshot_sha256=current['snapshot_sha256'],
                   current_scope_sha256=scope, history_sha256=history_sha256,
                   comparison=comparison, historical_only=True, current_status='NOT_REVALIDATED',
                   history_used_for_scoring=False, current_decision=False,
                   independently_verified=False, external_authority=False,
                   dispatch_enabled=False, execution_eligible=False, release_eligible=False)
    result = dict(payload, context_sha256=_digest(payload))
    permit()
    return result
