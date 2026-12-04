"""Owner-side candidate memory broker, never a model tool or training grant.

The caller owns the exclusive runtime, resolves the current saved plan, and
supplies explicitly selected local evidence bytes. Byte equality does not prove
successful work, authentic evidence or factual correctness. No raw artifact or
path is stored. Role labels describe the owner's selected workflow, not an
independently authenticated agent identity.
"""
from hashlib import sha256

from .shared_knowledge import _pin, _validate

MAX_EVIDENCE_BYTES = 16 * 1024**2
_ROLES = ('scout', 'council', 'operator')
_FIELDS = {'remember': {'task_id', 'evidence_bytes', 'evidence_sha256', 'outcome', 'note'},
           'recall': set(), 'forget': {'lesson_id'}}


def run_knowledge_action(vault, action, plan_id, *, role, confirmed, permit,
                         current_scope, now, **inputs):
    """One confirmed operation; bind every vault authorization to the saved plan."""
    if confirmed is not True:
        raise PermissionError('KNOWLEDGE_CONFIRMATION_REQUIRED')
    if (type(action) is not str or action not in _FIELDS or set(inputs) != _FIELDS[action] or
            type(role) is not str or role not in _ROLES):
        raise ValueError('KNOWLEDGE_INVALID_ACTION')
    _pin(plan_id)
    if action == 'remember':
        evidence = inputs['evidence_bytes']
        if type(evidence) is not bytes or not 1 <= len(evidence) <= MAX_EVIDENCE_BYTES:
            raise ValueError('KNOWLEDGE_EVIDENCE_SIZE')
        data = dict(scope=plan_id, origin=role, task_id=inputs['task_id'],
                    evidence_sha256=inputs['evidence_sha256'], outcome=inputs['outcome'],
                    note=inputs['note'])
        _validate(data)
    elif action == 'forget':
        _pin(inputs['lesson_id'])

    denied = False

    def check():
        nonlocal denied
        if not denied:
            try:
                permit()
                resolved = current_scope()
                if type(resolved) is not str or resolved != plan_id:
                    raise PermissionError
                permit()
            except Exception:
                denied = True
        if denied:
            raise PermissionError('KNOWLEDGE_SCOPE_UNAVAILABLE')

    def halted():
        nonlocal denied
        if not denied:
            try:
                permit()
            except Exception:
                denied = True
        return denied

    def authorize(selected_role, scope, operation):
        if (selected_role, scope, operation) != (role, plan_id, action):
            return False
        check()
        return True

    check()
    opts = dict(role=role, scope=plan_id, now=now, approved=True,
                authorize=authorize, halt_check=halted)
    result = dict(candidate_only=True, independently_verified=False,
                  training_authorized=False, external_authority=False)
    if action == 'remember':
        if sha256(evidence).hexdigest() != data['evidence_sha256']:
            raise ValueError('KNOWLEDGE_EVIDENCE_MISMATCH')
        key = vault.remember(task_id=data['task_id'], evidence_sha256=data['evidence_sha256'],
                             outcome=data['outcome'], note=data['note'], **opts)
        result.update(state='RECORDED_CANDIDATE', lesson_id=key)
    elif action == 'recall':
        result.update(state='CANDIDATES', lessons=vault.recall(**opts))
    else:
        removed = vault.forget(lesson_id=inputs['lesson_id'], **opts)
        result.update(state='FORGOTTEN' if removed else 'ABSENT')
    check()
    return result
