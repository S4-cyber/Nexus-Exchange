"""Owner-side bounded archive operations; no delivery or external authority."""
import re
from .diplomat_followup import retain_reviewed_followup, recall_reviewed_followup

_ID = re.compile(r'[0-9a-f]{64}')


def run_followup_action(archive, action, draft_id, recipient_id, *, expected,
                        confirmed, preview, scope, permit, now):
    """Use trusted fresh scope/preview callbacks under runtime serialization."""
    if confirmed is not True:
        raise PermissionError('DIPLOMAT_LOCAL_CONFIRMATION_REQUIRED')
    if (type(action) is not str or action not in ('retain', 'recall', 'forget') or
            any(type(v) is not str or not _ID.fullmatch(v) for v in (draft_id, recipient_id))):
        raise ValueError('DIPLOMAT_INVALID_ARCHIVE_ACTION')
    selected = (draft_id, recipient_id)

    def check():
        permit()
        if scope() != selected:
            raise ValueError('DIPLOMAT_ARCHIVE_SCOPE_CHANGED')
        permit()

    def fresh():
        check()
        value = preview()
        if type(value) is not dict or (value.get('draft_id'), value.get('recipient_id')) != selected:
            raise ValueError('DIPLOMAT_ARCHIVE_SCOPE_CHANGED')
        permit()
        return value

    check()
    if action == 'forget':
        if expected is not None:
            raise ValueError('DIPLOMAT_INVALID_ARCHIVE_ACTION')
        denied = False

        def halted():
            nonlocal denied
            if not denied:
                try:
                    check()
                except Exception:
                    denied = True
            return denied

        removed = archive.forget(*selected, now=now, approved=True, halt_check=halted)
        if halted():
            raise PermissionError('DIPLOMAT_ARCHIVE_SCOPE_BLOCKED')
        if type(removed) is not bool:
            raise ValueError('DIPLOMAT_INVALID_ARCHIVE_RESULT')
        state = 'FORGOTTEN' if removed else 'ABSENT'
    else:
        if type(expected) is not dict or (expected.get('draft_id'), expected.get('recipient_id')) != selected:
            raise ValueError('DIPLOMAT_ARCHIVE_SCOPE_CHANGED')
        if action == 'retain':
            retain_reviewed_followup(archive, expected, preview=fresh, permit=permit,
                                     now=now, confirmed=True)
            state = 'RETAINED'
        else:
            result = recall_reviewed_followup(archive, expected, preview=fresh, permit=permit,
                                             now=now, confirmed=True)
            state = 'ABSENT' if result is None else 'MATCHED'
    check()
    return dict(state=state, historical_only=True, external_authority=False, send_enabled=False)
