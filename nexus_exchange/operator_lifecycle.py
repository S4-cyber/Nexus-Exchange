"""Read-only artifact-to-collection projection, never commercial execution."""

_NOTES = {None: 'NO_LOCAL_CLAIM',
          'acceptance_claim_noted': 'ACCEPTANCE_CLAIM_UNVERIFIED',
          'revision_request_noted': 'REVISION_REQUEST_UNVERIFIED',
          'rejection_claim_noted': 'REJECTION_CLAIM_UNVERIFIED'}
_OPEN = ('SIM_NOT_DUE', 'SIM_DUE_TODAY', 'SIM_OVERDUE')


def lifecycle_stages(note, status, received, outstanding, *, evidence_changed=False):
    """Classify independently validated historical facts; no grants of authority."""
    if (note is not None and type(note) is not str) or note not in _NOTES:
        raise ValueError('invalid local claim kind')
    if type(evidence_changed) is not bool:
        raise ValueError('invalid evidence change state')
    if status is None:
        if received is not None or outstanding is not None or evidence_changed:
            raise ValueError('unexpected simulation facts')
        collection = 'NO_LOCAL_SIMULATION'
    else:
        if (type(status) is not str or type(received) is not int or
                type(outstanding) is not int or min(received, outstanding) < 0):
            raise ValueError('invalid modeled balances')
        if status == 'SIM_NOT_YET_ISSUED' and received == outstanding == 0:
            collection = 'MODEL_NOT_YET_ISSUED'
        elif status == 'SIM_SETTLED_AS_OF' and received > 0 and outstanding == 0:
            collection = 'MODEL_SETTLED'
        elif status in _OPEN and outstanding > 0:
            collection = 'MODEL_PARTIAL' if received else 'MODEL_UNPAID'
        else:
            raise ValueError('inconsistent modeled balance state')
        if evidence_changed:
            collection = 'HISTORICAL_MODEL_HELD'
        elif note != 'acceptance_claim_noted':
            raise ValueError('missing pinned local acceptance claim')
    return dict(artifact='LOCAL_QA_AND_REGISTRATION_RECORDED',
                external_delivery='NOT_AUTHORIZED_OR_VERIFIED',
                acceptance=_NOTES[note],
                invoice='NO_LOCAL_SIMULATION' if status is None else 'SIMULATION_RECORDED',
                collection=collection, real_revenue='NOT_ESTABLISHED')


def project_lifecycle(obligation, record, plan_id, *, as_of, halted=None):
    """Reconstruct bounded metadata from validated obligation and invoice chains."""
    from .digital_deliverable import _permit
    from .deliverable_obligations import _FLAGS_EXTRA
    from .obligation_workspace import validate_record
    from .finance_workspace import aging
    from .simulated_receivables import _date, _FLAGS
    from .lead_store import _digest, _json
    _permit(halted)
    _date(as_of)
    checked = validate_record(obligation, plan_id)
    notes = checked['notes']
    note = notes[-1]['kind'] if notes else None
    projection = None if record is None else aging(record, checked, as_of)
    stages = lifecycle_stages(note,
        None if projection is None else projection['status'],
        None if projection is None else projection['simulated_received_as_of_cents'],
        None if projection is None else projection['simulated_outstanding_as_of_cents'],
        evidence_changed=False if projection is None else projection['evidence_changed'])
    payload = dict(format='nexus-held-operator-lifecycle-v1', mode='SIMULATION_ONLY',
        historical_only=True, plan_id=plan_id, obligation_id=checked['obligation_id'],
        obligation_head_sha256=checked['head_sha256'],
        qa_report_sha256=checked['binding']['qa_report']['report_sha256'],
        artifact_sha256=checked['binding']['qa_report']['artifact_sha256'],
        scout_review_scope_sha256=checked.get('scout_review', {}).get('review_scope_sha256'),
        invoice_id=None if record is None else record['invoice']['invoice_id'],
        receipt_head_sha256=None if record is None else record['head_sha256'],
        aging_sha256=None if projection is None else projection['projection_sha256'],
        as_of=as_of, stages=stages,
        **dict.fromkeys((*_FLAGS_EXTRA, *_FLAGS, 'commercial_delivery_completed'), False))
    return dict(payload, lifecycle_sha256=_digest(_json(payload)))


def lifecycle_text(report):
    return '\n'.join(['HELD ARTIFACT-TO-COLLECTION LIFECYCLE — SIMULATION ONLY',
        'Retained record status; not an as-of reconstruction of evidence notes.',
        'Model date: ' + report['as_of'],
        *(key.replace('_', ' ').title() + ': ' + value.replace('_', ' ')
          for key, value in report['stages'].items()),
        'Scout review scope: ' + (report['scout_review_scope_sha256'] or 'Not retained'),
        'Lifecycle fingerprint: ' + report['lifecycle_sha256'],
        'No actual delivery, acceptance, payment, revenue or authority established.'])
