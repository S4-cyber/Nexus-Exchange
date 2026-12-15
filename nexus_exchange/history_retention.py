"""Explicit, award-scoped retention planning for local observation memory."""
from copy import deepcopy
from hmac import compare_digest

from .usaspending_history import _AWARD, _HASH, _stamp, validate_history
from .usaspending_transactions import _digest, _identifier


def preview_retention(state, *, award_id, before):
    """Select older observations, always preserving the latest for this award.

    The cutoff is canonical UTC retrieval time, strictly exclusive. The plan
    pins the entire validated state, including other awards, to reject drift.
    No expiry runs automatically and no source deletion is implied.
    """
    _identifier(award_id, _AWARD)
    cutoff = _stamp(before)
    state = validate_history(state)
    scoped = [b for b in state['batches'] if b['award_id'] == award_id]
    remove = [b['batch_sha256'] for b in scoped[:-1]
              if _stamp(b['retrieved_at']) < cutoff]
    plan = dict(format='nexus-history-retention-v1', award_id=award_id,
                before=before, state_sha256=_digest(state),
                remove_batch_sha256=remove, remove_count=len(remove),
                retained_scope_count=len(scoped) - len(remove),
                external_authority=False, execution_eligible=False)
    plan['plan_sha256'] = _digest(plan)
    return plan


def apply_retention(state, *, award_id, before, expected_plan_sha256, confirmed=None):
    """Pure compare-and-project; caller must serialize load through save."""
    if confirmed is not True:
        raise PermissionError('explicit retention confirmation required')
    _identifier(expected_plan_sha256, _HASH)
    plan = preview_retention(state, award_id=award_id, before=before)
    if not compare_digest(plan['plan_sha256'], expected_plan_sha256):
        raise ValueError('retention preview no longer matches')
    remove = set(plan['remove_batch_sha256'])
    result = deepcopy(state)
    result['batches'] = [b for b in result['batches'] if b['batch_sha256'] not in remove]
    return validate_history(result)
