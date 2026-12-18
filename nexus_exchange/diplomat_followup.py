"""Bind protected local follow-up retention to an exact reviewed preview.

Trusted desktop callers supply the canonical preview callback, local archive,
clock and runtime permit check. Callers must serialize writers. This is not
atomic with thread history and cannot grant external or delivery authority.
"""
import re

_FIELDS = ('draft_id', 'recipient_id', 'thread_id', 'head',
           'reply_event_sha256', 'evidence_reference')
_FLAGS = ('external_authority', 'send_enabled', 'recipient_verified',
          'reviewer_authenticated', 'current_decision', 'independently_verified',
          'mailbox_control_verified', 'source_authenticity_verified', 'contact_permission_verified')
_SCHEMA = {*_FIELDS, *_FLAGS, 'body', 'historical_only'}
_DIGEST = re.compile(r'[0-9a-f]{64}')
_EVIDENCE = re.compile(r'sha256:[0-9a-f]{64};bytes:([1-9][0-9]{0,8})')
_MAX_BYTES = 4096


def _snapshot(value):
    if (type(value) is not dict or len(value) != len(_SCHEMA) or set(value) != _SCHEMA or
            value['historical_only'] is not True or any(value[k] is not False for k in _FLAGS) or
            any(type(value[k]) is not str or not _DIGEST.fullmatch(value[k]) for k in _FIELDS[:-1])):
        raise ValueError('DIPLOMAT_INVALID_FOLLOWUP_PREVIEW')
    ref = value['evidence_reference']
    match = _EVIDENCE.fullmatch(ref) if type(ref) is str else None
    body = value['body']
    if (match is None or int(match.group(1)) > 16*1024*1024 or type(body) is not str or
            not 1 <= len(body) <= _MAX_BYTES or not body.startswith('LOCAL FOLLOW-UP DRAFT — DO NOT SEND\n')):
        raise ValueError('DIPLOMAT_INVALID_FOLLOWUP_PREVIEW')
    # All accepted values are immutable primitives. Never retain a mutable UI dict.
    return dict(value)


def render_followup(preview):
    """Exact local text shared by display, owner review, export and protected retention."""
    selected = _snapshot(preview)
    payload = selected['body'] + '\n\n' + '\n'.join(k+': '+selected[k] for k in _FIELDS) + '\n'
    try:
        if len(payload.encode('utf-8')) > _MAX_BYTES:
            raise ValueError('DIPLOMAT_FOLLOWUP_TOO_LARGE')
    except UnicodeError:
        raise ValueError('DIPLOMAT_INVALID_FOLLOWUP_PREVIEW') from None
    return payload


def _prepare(expected, *, preview, permit, confirmed):
    if confirmed is not True:
        raise PermissionError('DIPLOMAT_LOCAL_CONFIRMATION_REQUIRED')
    permit()
    selected = _snapshot(expected)
    if _snapshot(preview()) != selected:
        raise ValueError('DIPLOMAT_FOLLOWUP_CHANGED')
    permit()
    payload = render_followup(selected)

    denied = False

    def halt_check():
        nonlocal denied
        if not denied:
            try:
                permit()
                denied = _snapshot(preview()) != selected
                permit()
            except Exception:
                denied = True
        return denied

    return selected, payload, halt_check


def retain_reviewed_followup(archive, expected, *, preview, permit, now, confirmed=None):
    """Store exactly one reviewed local snapshot including its provenance.

    The archive invokes the latched guard at each existing admission checkpoint.
    A thread change after the final checkpoint may still race with replacement;
    retention is never registration of a thread event or evidence of delivery.
    """
    selected, payload, halt_check = _prepare(expected, preview=preview, permit=permit,
                                             confirmed=confirmed)
    archive.save(selected['draft_id'], selected['recipient_id'], payload,
                 now=now, approved=True, halt_check=halt_check)


def recall_reviewed_followup(archive, expected, *, preview, permit, now, confirmed=None):
    """Only recall if retained bytes still match the current reviewed preview.

    Missing/expired snapshots return None. Stale historical snapshots are not
    current drafts; they require a separate historical-only review/deletion UI.
    """
    selected, payload, halt_check = _prepare(expected, preview=preview, permit=permit,
                                             confirmed=confirmed)
    result = archive.recall(selected['draft_id'], selected['recipient_id'],
                            now=now, approved=True, halt_check=halt_check)
    if halt_check() is not False:
        raise PermissionError('DIPLOMAT_FOLLOWUP_RECALL_BLOCKED')
    if result is not None and (result.draft_id != selected['draft_id'] or
            result.recipient_id != selected['recipient_id'] or result.body != payload or
            result.external_authority is not False or result.delivery_verified is not False):
        raise ValueError('DIPLOMAT_RETAINED_FOLLOWUP_CHANGED')
    return result
