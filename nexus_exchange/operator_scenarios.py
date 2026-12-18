"""Scope local RFQ drafts to a saved Scout plan and declared Atlas supplier.

Only local research: neither declaration matching nor a draft acknowledgment
verifies a supplier, buyer, available capacity, price, recipient or authority.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import os

from .operator_drafts import DraftStore, _digest, _hash, _json, _permit, _stamp, prepare_rfq

MAX_SUPPLIER_AGE = timedelta(hours=24)


def _normalize_supplier(raw):
    from .atlas import normalize_party
    return normalize_party(raw)


def supplier_digest(party):
    """Canonical fingerprint of a normalized declared Atlas profile."""
    capacity = format(party.capacity, 'f')
    if '.' in capacity:
        capacity = capacity.rstrip('0').rstrip('.')
    value = dict(version=1, key=party.key, scheme=party.scheme, identifier=party.identifier,
                 name=party.name, roles=party.roles, classifications=party.classifications,
                 regions=party.regions, currency=party.currency, capacity=capacity,
                 source_url=party.source_url, observed_at=_stamp(party.observed_at))
    return _digest(_json(value))


def validate_draft_evidence(draft, report):
    """Bind locally generated Council evidence to a single scoped quotation."""
    from .operator_drafts import _FLAGS, _validated
    from .council_scout import validate_evidence

    request = _validated(draft)['request']
    if ('supplier_profile_sha256' not in request or type(report) is not dict
            or set(report) != {'draft_id', 'evidence', *_FLAGS}
            or any(report[field] is not False for field in _FLAGS)
            or report['draft_id'] != draft['draft_id']):
        raise ValueError('invalid Operator evidence scope')
    snapshot = validate_evidence(report['evidence'])['snapshot']
    if (snapshot['plan_id'] != request['plan_id']
            or any(snapshot['context'][field] != request[field]
                   for field in ('observation_sha256', 'profile_revision'))):
        raise ValueError('Scout evidence outside saved draft scope')
    return report


class OperatorScenario:
    """Trusted local adapter; explicit inputs, fixed current archive, no dispatch.

    Cross-database checks bracket writes but do not provide distributed
    atomicity. A committed historical draft or acknowledgment may survive a
    later scope failure; the result is withheld in that case.
    """
    def __init__(self, directory, *, halt_check, clock=None):
        if not callable(halt_check) or (clock is not None and not callable(clock)):
            raise ValueError('trusted halt and clock callbacks required')
        self.directory = Path(directory)
        self.halt_check = halt_check
        self.clock = clock or (lambda:datetime.now(timezone.utc))
        self.path = self.directory / 'operator.sqlite3'

    def _allowed(self):
        _permit(self.halt_check())

    def _time(self):
        now = self.clock()
        _stamp(now)
        return now.astimezone(timezone.utc)

    def _inspect(self, plan_id, now):
        from .scenario_council import ScenarioCouncil
        return ScenarioCouncil(self.directory, halt_check=self.halt_check,
                               clock=lambda:now).inspect(plan_id)

    def _storage(self, *, existing=False, read_only=False):
        if read_only:
            return DraftStore(self.path, existing_only=True, read_only=True)
        if os.path.lexists(self.path):
            if self.path.is_symlink() or not self.path.is_file():
                raise ValueError('invalid local Operator database path')
        elif existing:
            raise ValueError('saved draft history unavailable')
        return DraftStore(self.path,existing_only=os.path.lexists(self.path))

    def _prepare(self, plan_id, supplier, *, region, items, now):
        self._allowed()
        _hash(plan_id)
        snapshot = self._inspect(plan_id, now)
        self._allowed()
        if (type(snapshot) is not dict or snapshot.get('plan_id') != plan_id
                or snapshot.get('source_hold') is not None
                or any(snapshot.get(k) is not False for k in
                       ('external_authority','execution_eligible','independently_verified'))):
            raise ValueError('current source and scenario scope required for drafting')
        context = snapshot['context']
        party = _normalize_supplier(supplier)
        if ('supplier' not in party.roles or party.currency != 'USD'
                or party.observed_at > now or now-party.observed_at > MAX_SUPPLIER_AGE):
            raise ValueError('declared supplier role, currency or freshness mismatch')
        raw = dict(plan_id=plan_id, observation_sha256=context['observation_sha256'],
                   profile_revision=context['profile_revision'],
                   supplier=dict(scheme=party.scheme, identifier=party.identifier),
                   supplier_profile_sha256=supplier_digest(party), region=region,
                   currency='USD', items=items)
        draft = prepare_rfq(raw, halted=False)
        request = draft['request']
        codes = {(item['classification']['scheme'], item['classification']['code'])
                 for item in request['items']}
        if request['region'] not in party.regions or not codes.issubset(party.classifications):
            raise ValueError('declared supplier region or classification mismatch')
        self._allowed()
        return draft

    def prepare(self, plan_id, supplier, *, region, items):
        self._allowed()
        return self._prepare(plan_id, supplier, region=region, items=items, now=self._time())

    def _recheck(self, draft, supplier):
        request = draft['request']
        current = self.prepare(request['plan_id'], supplier, region=request['region'], items=request['items'])
        if current != draft:
            raise ValueError('draft scope changed; create a new draft')

    @staticmethod
    def _history_view(record):
        return dict(record, supplier_scope_pinned='supplier_profile_sha256' in record['draft']['request'])

    def save(self, plan_id, supplier, *, region, items):
        return self._save(plan_id, supplier, region=region, items=items)

    def save_reviewed(self, plan_id, supplier, *, region, items, expected_draft_id, confirmed=None):
        self._allowed()
        if confirmed is not True:
            raise PermissionError('explicit local draft save confirmation required')
        _hash(expected_draft_id)
        return self._save(plan_id, supplier, region=region, items=items, expected_draft_id=expected_draft_id)

    def _save(self, plan_id, supplier, *, region, items, expected_draft_id=None):
        self._allowed()
        now = self._time()
        draft = self._prepare(plan_id, supplier, region=region, items=items, now=now)
        if expected_draft_id is not None and draft['draft_id'] != expected_draft_id:
            raise ValueError('draft scope changed; preview again')
        self._allowed()
        with self._storage() as store:
            result = store.save(draft, now=now, halted=False)
        self._recheck(draft, supplier)
        return self._history_view(result)

    def history(self, plan_id, draft_id):
        """Exact historical saved draft, including legacy unpinned records."""
        self._allowed()
        _hash(plan_id)
        _hash(draft_id)
        with self._storage(existing=True, read_only=True) as store:
            result = store.get(draft_id, halted=False)
        self._allowed()
        if result is None or result['draft']['request']['plan_id'] != plan_id:
            raise ValueError('saved draft outside selected plan')
        return self._history_view(result)

    def scout_evidence(self, plan_id, *, draft_id):
        """Read current holds even when the historical draft can no longer be created."""
        from .operator_drafts import _FLAGS
        from .scenario_council import ScenarioCouncil

        record = self.history(plan_id, draft_id)
        if not record['supplier_scope_pinned']:
            raise ValueError('scoped draft required for Scout review')
        council = ScenarioCouncil(self.directory, halt_check=self.halt_check, clock=self.clock)
        report = dict(draft_id=draft_id, evidence=council.scout_evidence(plan_id),
                      **dict.fromkeys(_FLAGS, False))
        validate_draft_evidence(record['draft'], report)
        # Separate databases. Withhold the view on observed draft or state drift.
        if self.history(plan_id, draft_id) != record:
            raise ValueError('draft changed during Scout review')
        self._allowed()
        return report

    def history_list(self, plan_id, *, limit=100):
        self._allowed()
        _hash(plan_id)
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError('invalid draft history limit')
        if not os.path.lexists(self.path):
            from .operator_drafts import _FLAGS
            result = dict(plan_id=plan_id,rows=[],truncated=False,historical_only=True,
                          **dict.fromkeys(_FLAGS,False))
        else:
            with self._storage(existing=True, read_only=True) as store:
                result = store.list_plan(plan_id,limit=limit,halted=False)
            result['rows'] = [self._history_view(row) for row in result['rows']]
        self._allowed()
        return result

    def acknowledge(self, plan_id, draft_id, supplier, *, confirmed=None):
        self._allowed()
        if confirmed is not True:
            raise PermissionError('explicit local draft acknowledgment required')
        record = self.history(plan_id, draft_id)
        if not record['supplier_scope_pinned']:
            raise ValueError('legacy unpinned draft requires a newly scoped draft')
        draft = record['draft']
        self._recheck(draft, supplier)
        now = self._time()
        self._allowed()
        with self._storage(existing=True) as store:
            result = store.acknowledge(draft_id, confirmed=True, now=now, halted=False)
        self._recheck(draft, supplier)
        return self._history_view(result)

    def _recipient_candidate(self,plan_id,draft_id,supplier,recipient,evidence_path):
        self._allowed()
        from .operator_recipients import validate_declaration,prepare_recipient
        from .evidence import fingerprint
        record=self.history(plan_id,draft_id)
        draft=record["draft"]
        if not record["supplier_scope_pinned"]:
            raise ValueError("recipient declaration requires a scoped RFQ")
        self._recheck(draft,supplier)
        party=_normalize_supplier(supplier)
        # Reject malformed declarations before opening the explicitly selected file.
        validate_declaration(draft,recipient,organization_name=party.name,now=self._time(),halted=False)
        evidence=fingerprint(evidence_path,halted=self.halt_check(),halt_check=self.halt_check)
        self._recheck(draft,supplier)
        candidate=prepare_recipient(draft,recipient,organization_name=party.name,
            evidence_reference=evidence,now=self._time(),halted=False)
        self._allowed()
        return draft,candidate

    def recipient_preview(self,plan_id,draft_id,supplier,recipient,evidence_path):
        """Local inspection/fingerprint only, no contact record saved."""
        _,candidate=self._recipient_candidate(plan_id,draft_id,supplier,recipient,evidence_path)
        return candidate

    def recipient_save(self,plan_id,draft_id,supplier,recipient,evidence_path,expected_recipient_id,*,confirmed=None):
        self._allowed()
        if confirmed is not True:
            raise PermissionError("explicit local recipient-record confirmation required")
        _hash(expected_recipient_id)
        draft,candidate=self._recipient_candidate(plan_id,draft_id,supplier,recipient,evidence_path)
        if candidate["recipient_id"]!=expected_recipient_id:
            raise ValueError("recipient evidence or declaration changed; preview again")
        from .operator_recipients import RecipientStore
        path=self.directory/"operator-recipients.sqlite3"
        self._allowed()
        with RecipientStore(path,existing_only=os.path.lexists(path)) as store:
            result=store.save(draft,candidate,now=self._time(),confirmed=True,halted=False)
        # Separate stores: a historical record can survive a post-commit scope failure.
        self._recheck(draft,supplier)
        self._allowed()
        return result

    def recipient_history(self,plan_id,draft_id,*,limit=100):
        self._allowed()
        from .operator_recipients import RecipientStore,_scope,_FLAGS_EXTRA
        if type(limit) is not int or not 1<=limit<=100:
            raise ValueError("invalid recipient history limit")
        record=self.history(plan_id,draft_id)
        draft=record["draft"]
        scope=_scope(draft)
        path=self.directory/"operator-recipients.sqlite3"
        if not os.path.lexists(path):
            result=dict(scope=scope,rows=[],truncated=False,historical_only=True,
                **dict.fromkeys(_FLAGS_EXTRA,False))
        else:
            with RecipientStore(path,existing_only=True,read_only=True) as store:
                result=store.list_draft(draft,limit=limit,halted=False)
        self._allowed()
        return result


    def _thread_scope(self,plan_id,draft_id,recipient_id):
        self._allowed()
        from .operator_recipients import RecipientStore
        draft=self.history(plan_id,draft_id)["draft"]
        with RecipientStore(self.directory/"operator-recipients.sqlite3",existing_only=True,read_only=True) as store:
            record=store.get(draft,recipient_id,halted=False)
        if record is None:
            raise ValueError("saved recipient outside selected draft")
        self._allowed()
        return draft,record["candidate"]

    def recipient_evidence(self, plan_id, draft_id, recipient_id, evidence_path, *, confirmed=None):
        """Compare one selected file with a saved declaration without opening a thread."""
        from .evidence import verify_reference
        from .operator_recipients import _FLAGS_EXTRA
        self._allowed()
        if confirmed is not True:
            raise PermissionError("explicit local evidence selection required")
        scope = self._thread_scope(plan_id, draft_id, recipient_id)
        candidate = scope[1]
        match = verify_reference(evidence_path, candidate["evidence_reference"],
                                 halted=self.halt_check(), halt_check=self.halt_check)
        if self._thread_scope(plan_id, draft_id, recipient_id) != scope:
            raise ValueError("saved recipient changed during evidence comparison")
        self._allowed()
        return dict(dict.fromkeys(_FLAGS_EXTRA, False), **match, historical_only=True,
                    draft_id=draft_id, recipient_id=recipient_id)

    def correspondence_snapshot(self, plan_id, draft_id, recipient_id):
        """Exact existing local history; no new records, contact or dispatch."""
        from .correspondence_thread import ThreadStore
        self._allowed()
        draft, recipient = self._thread_scope(plan_id, draft_id, recipient_id)
        with ThreadStore(self.directory / "operator-threads.sqlite3",
                         existing_only=True, read_only=True) as store:
            thread = store.get(draft, recipient, halted=False)
        self._allowed()
        if thread is None:
            raise ValueError("existing correspondence thread required")
        return dict(draft=draft, recipient=recipient, thread=thread)

    def _event_snapshot(self, scope, expected_head, event_sha256):
        _hash(expected_head)
        _hash(event_sha256)
        before = self.correspondence_snapshot(*scope)
        thread = before["thread"]
        event = next((row for row in thread["events"] if row["event_sha256"] == event_sha256), None)
        if thread["head_sha256"] != expected_head or event is None:
            raise ValueError("thread or event changed; inspect again")
        return before, event

    def thread_scout(self, plan_id, *, draft_id, recipient_id, expected_head, event_sha256):
        """Join one saved event to current local source holds without reading evidence files."""
        from .correspondence_thread import _flags

        self._allowed()
        scope = (plan_id, draft_id, recipient_id)
        before, event = self._event_snapshot(scope, expected_head, event_sha256)
        review = self.scout_evidence(plan_id, draft_id=draft_id)
        validate_draft_evidence(before["draft"], review)
        if self.correspondence_snapshot(*scope) != before:
            raise ValueError("correspondence changed during Scout inspection")
        self._allowed()
        return dict(_flags(), historical_only=True, execution_eligible=False,
                    draft_review=review, draft_id=draft_id, recipient_id=recipient_id,
                    recipient_reference=before["recipient"]["evidence_reference"],
                    thread_id=before["thread"]["thread_id"], head_sha256=expected_head,
                    event_sha256=event_sha256, event_reference=event["evidence_reference"])

    def thread_evidence(self, plan_id, draft_id, recipient_id, expected_head, event_sha256,
                        evidence_path, *, confirmed=None):
        """Read one selected file against an event in the exact inspected history."""
        from .correspondence_thread import _flags
        from .evidence import verify_reference
        self._allowed()
        if confirmed is not True:
            raise PermissionError("explicit local evidence selection required")
        scope = (plan_id, draft_id, recipient_id)
        before, event = self._event_snapshot(scope, expected_head, event_sha256)
        thread = before["thread"]
        match = verify_reference(evidence_path, event["evidence_reference"],
                                 halted=self.halt_check(), halt_check=self.halt_check)
        if self.correspondence_snapshot(*scope) != before:
            raise ValueError("correspondence changed during evidence comparison")
        self._allowed()
        return dict(_flags(), **match, historical_only=True, draft_id=draft_id,
                    recipient_id=recipient_id, thread_id=thread["thread_id"],
                    head_sha256=expected_head, event_sha256=event_sha256)

    def thread_history(self,plan_id,draft_id,recipient_id):
        from .correspondence_thread import ThreadStore
        draft,recipient=self._thread_scope(plan_id,draft_id,recipient_id)
        path=self.directory/"operator-threads.sqlite3"
        if not os.path.lexists(path):
            self._allowed()
            return None
        with ThreadStore(path,existing_only=True,read_only=True) as store:
            result=store.get(draft,recipient,halted=False)
        self._allowed()
        return result

    def thread_open(self,plan_id,draft_id,recipient_id,supplier,*,confirmed=None):
        self._allowed()
        if confirmed is not True:
            raise PermissionError("explicit local thread confirmation required")
        from .correspondence_thread import ThreadStore
        draft,recipient=self._thread_scope(plan_id,draft_id,recipient_id)
        self._recheck(draft,supplier)
        path=self.directory/"operator-threads.sqlite3"
        self._allowed()
        with ThreadStore(path,existing_only=os.path.lexists(path)) as store:
            result=store.open(draft,recipient,now=self._time(),confirmed=True,halted=False)
        self._recheck(draft,supplier)
        self._allowed()
        return result

    def thread_append(self,plan_id,draft_id,recipient_id,supplier,kind,evidence_path,
                      expected_head,expected_evidence,*,confirmed=None):
        self._allowed()
        if confirmed is not True:
            raise PermissionError("explicit local event confirmation required")
        from .correspondence_thread import ThreadStore,_KINDS
        from .evidence import fingerprint,parse_reference
        if type(kind) is not str or kind not in _KINDS:
            raise ValueError("unknown or external correspondence event")
        _hash(expected_head)
        parse_reference(expected_evidence)
        draft,recipient=self._thread_scope(plan_id,draft_id,recipient_id)
        self._recheck(draft,supplier)
        # Reject a stale history before reading the explicitly chosen local file.
        current=self.thread_history(plan_id,draft_id,recipient_id)
        if current is None or current["head_sha256"]!=expected_head:
            raise ValueError("thread head changed; inspect again")
        observed=fingerprint(evidence_path,halted=self.halt_check(),halt_check=self.halt_check)
        if observed!=expected_evidence:
            raise ValueError("correspondence evidence changed; inspect again")
        self._recheck(draft,supplier)
        self._allowed()
        with ThreadStore(self.directory/"operator-threads.sqlite3",existing_only=True) as store:
            result=store.append(draft,recipient,kind=kind,evidence_reference=observed,
                now=self._time(),expected_head=expected_head,confirmed=True,halted=False)
        self._recheck(draft,supplier)
        self._allowed()
        return result

    def quote_compare(self, plan_id, entries, *, confirmed=None):
        """Compare explicit declarations against independently loaded local records.

        The reply digest binds a local simulated event, not the truth of the
        declared prices. This read-only projection is not a purchase decision.
        """
        self._allowed()
        if confirmed is not True:
            raise PermissionError("explicit local quotation review required")
        from .operator_drafts import _shape
        from .quote_comparison import compare_quotes, MAX_QUOTES
        _hash(plan_id)
        if type(entries) is not list or not 2 <= len(entries) <= MAX_QUOTES:
            raise ValueError("two to sixteen scoped declarations required")
        for entry in entries:
            _shape(entry, {"draft_id", "recipient_id", "supplier", "declaration"})
            _hash(entry["draft_id"])
            _hash(entry["recipient_id"])

        def load(entry):
            self._allowed()
            draft, recipient = self._thread_scope(
                plan_id, entry["draft_id"], entry["recipient_id"])
            self._recheck(draft, entry["supplier"])
            thread = self.thread_history(plan_id, entry["draft_id"], entry["recipient_id"])
            if thread is None:
                raise ValueError("saved simulated correspondence required")
            self._allowed()
            return dict(draft=draft, recipient=recipient, thread=thread,
                        declaration=entry["declaration"])

        snapshots = [load(entry) for entry in entries]
        # Validate bounded declarations before another database pass.
        compare_quotes(snapshots, now=self._time(), halted=self.halt_check())
        # Bracket the comparison with current scope and history checks. These
        # separate databases are not a distributed atomic snapshot.
        current = [load(entry) for entry in entries]
        if current != snapshots:
            raise ValueError("quotation scope or correspondence changed; review again")
        result = compare_quotes(current, now=self._time(), halted=self.halt_check())
        self._allowed()
        return result
