"""Local archive confirmation boundary; no provider or direct storage access."""
import re

_ID = re.compile(r'[0-9a-f]{64}')
_STATES = {'retain': ('RETAINED',), 'recall': ('MATCHED', 'ABSENT'),
           'forget': ('FORGOTTEN', 'ABSENT')}


def request_archive_action(action, draft_id, recipient_id, *, expected, permit,
                           still_current, confirm, dispatch):
    """Pin the reviewed selection across a modal confirmation and runtime call.

    The trusted runtime independently revalidates the complete saved scope and
    canonical preview. This boundary never grants contact or delivery authority.
    """
    permit()
    if (type(action) is not str or action not in _STATES or
            any(type(v) is not str or not _ID.fullmatch(v) for v in (draft_id, recipient_id))):
        raise ValueError('invalid local archive selection')
    if action == 'forget':
        if expected is not None:
            raise ValueError('forget requires only the exact historical selection')
        snapshot = None
    else:
        if (type(expected) is not dict or
                (expected.get('draft_id'), expected.get('recipient_id')) != (draft_id, recipient_id) or
                any(type(k) is not str or type(v) not in (str, bool) for k, v in expected.items())):
            raise ValueError('exact local follow-up preview required')
        snapshot = expected.copy()

    def check():
        if still_current() is not True or expected != snapshot:
            raise ValueError('local archive selection or preview changed')

    check()
    if confirm() is not True:
        return None
    permit()
    check()
    result = dispatch('followup_' + action, draft_id=draft_id, recipient_id=recipient_id,
                      expected=snapshot, confirmed=True)
    permit()
    check()
    if (type(result) is not dict or set(result) != {'state', 'historical_only', 'external_authority', 'send_enabled'} or
            result['historical_only'] is not True or result['external_authority'] is not False or
            result['send_enabled'] is not False or type(result['state']) is not str or
            result['state'] not in _STATES[action]):
        raise ValueError('invalid local archive status or authority')
    return result['state']
