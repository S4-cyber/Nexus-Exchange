"""Exclusive, fail-closed local desktop session and durable halt state.

Only the desktop owner invokes resume; worker threads observe a cooperative
threading.Event. The OS lock is held until workers have drained and close
returns. No external authorization or automatic task replay.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import Event, Lock, current_thread
from uuid import uuid4
import os

from .event_store import EventStore
from .governor import Action, decide
from .owner_runtime_review import OwnerRuntimeReview
from . import advisory_launch_marker as launch_marker
from .council_attempts import CouncilAttemptStore
from .advisory_attempts import AdvisoryAttemptStore, DB_NAME as ADVISORY_DB
from .scenario_council import ScenarioCouncil
from .dashboard_events import project
from .scout import _timestamp

_REASONS={"halted":{"startup","emergency","shutdown"},
          "offline_ready":{"explicit_resume"}}
MAX_REVISION=1000000000


def _lock(path):
    handle=path.open("a+b")
    try:
        handle.seek(0)
        if os.name=="nt":
            import msvcrt
            msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
        elif os.name=="posix":
            import fcntl
            fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        else:
            raise OSError("unsupported local locking platform")
        return handle
    except BaseException:
        handle.close()
        raise


class RuntimeGuard(OwnerRuntimeReview):
    """One cooperating application per trusted local data directory."""
    def __init__(self,directory,*,clock=None):
        self._stop=Event()
        self._halt_lock=Lock()
        self._halt_generation=0
        self._stop.set()
        self._faulted=False
        self._closed=False
        self._owner_thread=current_thread()
        self._council_active=False
        self._operator_active=False
        self._browser_active=False
        self._browser_job=None
        self._browser_executor=None
        self._advisory_active=False
        self._advisory_job=None
        self._advisory_executor=None
        self._advisory_reservation=None
        self._advisory_preview=None
        self._sam_consent = None
        self._sam_consent_busy = False
        self._owner_review = None
        self._owner_review_busy = False
        self.council_recovered_count=0
        self.council_escalated_count=0
        self.advisory_recovered_count=0
        self.advisory_escalated_count=0
        self._clock=clock or (lambda:datetime.now(timezone.utc))
        directory=Path(directory).resolve()
        self._directory=directory
        directory.mkdir(parents=True,exist_ok=True)
        try:
            self._lock=_lock(directory/"runtime.lock")
        except OSError:
            raise PermissionError("Exclusive local application ownership unavailable.") from None
        self.events=None
        try:
            self.events=EventStore(directory/"events.sqlite3")
            self.events.db.execute("PRAGMA synchronous=FULL")
            launch_marker.initialize(self.events.db)
            self.events.db.execute("""CREATE TABLE IF NOT EXISTS main.runtime_guard_v1(
                slot INTEGER PRIMARY KEY CHECK(slot=1),state TEXT NOT NULL,
                reason TEXT NOT NULL,revision INTEGER NOT NULL,changed_at TEXT NOT NULL)""")
            self._persist("halted","startup")
            self.recovered_count=self.events.recover_interrupted(now=self._clock())
            self.recover_council()
            if self._live_advisory_marker_pending():
                # The previous owner did not prove its child drained. A new
                # OS lock proves exclusive ownership, not process-tree death.
                self._faulted=True
            else:
                self.recover_advisory()
        except BaseException:
            try:
                if self.events is not None:
                    self.events.close()
            finally:
                self._lock.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self,*exc):
        self.close()

    def is_set(self):
        return self._stop.is_set()

    def _require_owner(self, *, preserve_sam_consent=False, preserve_owner_review=False):
        # Thread identifiers can be recycled after an owner exits. Keep the
        # original thread object, not its numeric identifier.
        if self._closed or self._lock.closed or current_thread() is not self._owner_thread:
            raise PermissionError("exclusive runtime owner thread required")
        # Conservative invalidation on another owner operation. A foreign
        # thread cannot burn an owner-held preview through this check.
        if not preserve_sam_consent:
            self._sam_consent = None
        if not preserve_owner_review:
            self._owner_review = None

    def _require_idle(self, *, preserve_owner_review=False):
        self._require_owner(preserve_owner_review=preserve_owner_review)
        if (self._council_active or self._operator_active or self._browser_active or self._advisory_active
                or project(self.events.read())["tasks"]):
            raise PermissionError("active worker must drain before local maintenance")

    def _sam_consent_revision(self, *, preserve_owner_review=False):
        """Sample actual local admission state, never an external permission."""
        idle = (lambda: self._require_idle(preserve_owner_review=True)) if preserve_owner_review else self._require_idle
        idle()
        status = self.status()
        if (self._faulted or self.is_set() or status['state'] != 'offline_ready'
                or status['advisory_cleanup_unconfirmed']
                or self._council_pending() or self._advisory_pending()
                or self.is_set()):
            raise PermissionError('SAM_CONSENT_NOT_MATCHED')
        # Pending-store inspection may invoke a trusted clock callback. Recheck
        # idle ownership and durable admission after those reads, not just halt.
        idle()
        latest = self.status()
        if (self._faulted or self.is_set() or latest['state'] != 'offline_ready'
                or latest['advisory_cleanup_unconfirmed']
                or latest['revision'] != status['revision']):
            raise PermissionError('SAM_CONSENT_NOT_MATCHED')
        return latest['revision']

    def preview_sam_registration_scope(self, uei, api_key):
        """Owner-only offline derivation against existing authenticated history.

        This is not consent, quota admission or a dispatch permit. The opaque
        result stays in trusted coordinator memory and must never be logged.
        Revalidate before any future reservation; no scope is persisted here.
        """
        return self._preview_sam_scope(uei, api_key, for_consent=False)

    def _preview_sam_registration_consent_scope(self, uei, api_key):
        """Private canonical consent scope includes the sealed retry history."""
        return self._preview_sam_scope(uei, api_key, for_consent=True)

    def _preview_sam_scope(self, uei, api_key, *, for_consent):
        revision = self._sam_consent_revision()
        from .sam_registration_seal import SealedRegistrationBudget
        try:
            budget = SealedRegistrationBudget(self._directory)
            scope = (budget.preview_consent_scope(uei, api_key) if for_consent
                     else budget.preview_scope(uei, api_key))
        except (OSError, ValueError):
            raise PermissionError('SAM_SCOPE_NOT_AVAILABLE') from None
        if self._sam_consent_revision() != revision:
            raise PermissionError('SAM_SCOPE_NOT_AVAILABLE')
        return dict(scope, external_authority=False, dispatch_enabled=False)

    @contextmanager
    def _sam_consent_operation(self):
        # The helper instances are replaced per preview; guard the shared slot
        # before any nested call can invalidate it or create another helper.
        self._require_owner(preserve_sam_consent=True, preserve_owner_review=True)
        if self._sam_consent_busy or getattr(self, '_owner_review_busy', False):
            raise PermissionError('SAM_CONSENT_NOT_MATCHED')
        self._owner_review = None
        self._sam_consent_busy = True
        try:
            yield
        finally:
            self._sam_consent_busy = False

    def prepare_sam_registration_consent(self, task, binding):
        """Offline owner preview for an opaque task and binding; no dispatch."""
        with self._sam_consent_operation():
            self._require_owner()
            from .sam_registration_consent import RegistrationConsent
            consent = RegistrationConsent(self._sam_consent_revision)
            token = consent.prepare(task, binding)
            self._sam_consent = consent
            return token

    def consume_sam_registration_consent(self, token, *, task, binding, confirmed=None):
        """Burn an owner preview before rechecking runtime; return no authority."""
        with self._sam_consent_operation():
            self._require_owner(preserve_sam_consent=True)
            consent, self._sam_consent = self._sam_consent, None
            from .sam_registration_consent import RegistrationConsent
            if type(consent) is not RegistrationConsent:
                raise PermissionError('SAM_CONSENT_NOT_MATCHED')
            return consent.consume(token, task=task, binding=binding, confirmed=confirmed)

    def prepare_canonical_sam_registration_consent(self, uei, api_key):
        """Offline canonical preview; never accept a caller-selected task ID."""
        with self._sam_consent_operation():
            self._require_owner()
            from .sam_canonical_consent import CanonicalRegistrationConsent
            consent = CanonicalRegistrationConsent(self._preview_sam_registration_consent_scope,
                                                   self._sam_consent_revision)
            token = consent.prepare(uei, api_key)
            self._sam_consent = consent
            return token

    def consume_canonical_sam_registration_consent(self, token, *, uei, api_key, confirmed=None):
        """Burn the preview and rederive authenticated scope; no dispatch."""
        with self._sam_consent_operation():
            self._require_owner(preserve_sam_consent=True)
            consent, self._sam_consent = self._sam_consent, None
            from .sam_canonical_consent import CanonicalRegistrationConsent
            if type(consent) is not CanonicalRegistrationConsent:
                raise PermissionError('SAM_CONSENT_NOT_MATCHED')
            return consent.consume(token, uei=uei, api_key=api_key, confirmed=confirmed)

    def preview_sam_registration_readiness(self, uei, api_key):
        """Owner-only local readiness; never consent, quota or dispatch.

        Invalidates any existing consent preview. The history pin is derived
        internally and checked again under the sealed ledger transaction.
        This observation must not be cached as admission for a later action.
        """
        with self._sam_consent_operation():
            revision = self._sam_consent_revision()
            from .sam_registration_seal import SealedRegistrationBudget
            try:
                now = self._clock()
                if self._sam_consent_revision() != revision:
                    raise PermissionError('SAM_READINESS_NOT_AVAILABLE')
                budget = SealedRegistrationBudget(self._directory)
                pin = budget.preview_consent_scope(uei, api_key)['binding']
                result = budget.preview_reservation_readiness(
                    uei, api_key, expected_binding=pin, now=now)
                if (type(result) is not dict or set(result) != {
                        'local_readiness', 'external_authority', 'dispatch_enabled'}
                        or result['local_readiness'] is not True
                        or result['external_authority'] is not False
                        or result['dispatch_enabled'] is not False):
                    raise PermissionError('SAM_READINESS_NOT_AVAILABLE')
            except (OSError, ValueError, KeyError, TypeError):
                raise PermissionError('SAM_READINESS_NOT_AVAILABLE') from None
            if self._sam_consent_revision() != revision:
                raise PermissionError('SAM_READINESS_NOT_AVAILABLE')
            return dict(local_readiness=True, external_authority=False, dispatch_enabled=False)

    def sam_accounting_status(self):
        """Inspect canonical local accounting under exclusive idle ownership.

        Allowed during halt for oversight only. Does not create files, clear
        reservations, grant consent, or start a worker.
        """
        self._require_idle()
        self.status()
        if self._faulted:
            raise PermissionError("runtime unavailable for SAM accounting inspection")
        from .sam_registration_key import RegistrationKeyVault
        from .sam_registration_seal import SealedRegistrationBudget
        from .sam_accounting_oversight import inspect_accounting
        return inspect_accounting(SealedRegistrationBudget(self._directory),
                                  RegistrationKeyVault(self._directory).path,
                                  now=self._clock())

    @contextmanager
    def _history_reservation(self):
        """Hold the local Operator maintenance slot for one history operation.

        The scoped callback expires with this operation. It is an observation
        immediately before publication, not an atomic file replacement permit.
        """
        self._reserve_local_action(Action.DRAFT)
        active = True
        try:
            with self._halt_lock:
                generation = self._halt_generation

            def permit():
                self._require_owner()
                if not active or self._faulted or self.is_set():
                    raise PermissionError("transaction history operation unavailable")
                state = self.status()
                if (state['state'] != 'offline_ready'
                        or state['advisory_cleanup_unconfirmed'] is not False
                        or self._council_pending() or self._advisory_pending()
                        or project(self.events.read())["tasks"]):
                    raise PermissionError("transaction history requires recovered runtime")
                self._require_owner()
                with self._halt_lock:
                    if (not active or self._closed or self._faulted
                            or self._halt_generation != generation
                            or self._operator_active is not True
                            or self._council_active or self._browser_active or self._advisory_active
                            or not decide(Action.DRAFT, halted=self.is_set()).allowed):
                        raise PermissionError("transaction history operation unavailable")

            permit()
            yield permit
            permit()
        finally:
            active = False
            self._operator_active = False

    def read_transaction_history(self, *, award_id, confirmed=None):
        """Owner-selected offline history, never current provider verification."""
        if confirmed is not True:
            raise PermissionError("explicit local history confirmation required")
        with self._history_reservation() as permit:
            from .usaspending_history_vault import TransactionHistory
            return TransactionHistory(self._directory, permit=permit).read(award_id=award_id)

    def inspect_award_revision_context(self, plan_id, *, award_id, confirmed=None):
        """Explicit local Council history projection; never a Council attempt."""
        if confirmed is not True:
            raise PermissionError("explicit award revision context consent required")
        with self._history_reservation() as permit:
            from .award_revision_context import build_award_revision_context
            from .usaspending_history_vault import TransactionHistory
            council = ScenarioCouncil(self._directory, halt_check=self.is_set, clock=self._clock)
            history = TransactionHistory(self._directory, permit=permit)
            def read_history(*, award_id, confirmed=None):
                if confirmed is not True:
                    raise PermissionError("explicit local history confirmation required")
                permit()
                return history.read(award_id=award_id)
            return build_award_revision_context(plan_id, award_id, confirmed=True,
                inspect=lambda: council.inspect(plan_id), read_history=read_history,
                permit=permit, clock=self._clock)

    def record_transaction_history(self, pages, *, award_id, retrieved_at, confirmed=None):
        """Record owned offline fixture bytes under the existing session lock."""
        if confirmed is not True:
            raise PermissionError("explicit local history confirmation required")
        with self._history_reservation() as permit:
            from .usaspending_history_vault import TransactionHistory
            return TransactionHistory(self._directory, permit=permit).record(
                pages, award_id=award_id, retrieved_at=retrieved_at)

    def preview_transaction_retention(self, *, award_id, before, confirmed=None):
        """Owner-only offline retention preview; never writes history."""
        if confirmed is not True:
            raise PermissionError("explicit local retention confirmation required")
        with self._history_reservation() as permit:
            from .usaspending_history_vault import TransactionHistory
            return TransactionHistory(self._directory, permit=permit).preview_retention(
                award_id=award_id, before=before)

    def apply_transaction_retention(self, *, award_id, before, expected_plan_sha256, confirmed=None):
        """Apply an explicitly confirmed exact-state retention plan under the session lock."""
        if confirmed is not True:
            raise PermissionError("explicit local retention confirmation required")
        with self._history_reservation() as permit:
            from .usaspending_history_vault import TransactionHistory
            return TransactionHistory(self._directory, permit=permit).apply_retention(
                award_id=award_id, before=before, expected_plan_sha256=expected_plan_sha256,
                confirmed=True)

    def _council_path(self):
        path=self._directory/"council.sqlite3"
        if not os.path.lexists(path):
            return None
        if path.is_symlink() or not path.is_file():
            raise ValueError("invalid local Council database path")
        return path

    def _council_pending(self):
        path=self._council_path()
        if path is None:
            return 0
        with CouncilAttemptStore(path,existing_only=True) as store:
            return store._runtime_pending(now=self._clock())

    def recover_council(self):
        """Halted maintenance only, under actual exclusive local ownership.

        The desktop caller must also ensure its worker future has drained.
        Never run predicates, dispatch, or clear the halt during recovery.
        """
        self._require_idle()
        if self._faulted or not self.is_set():
            raise PermissionError("halted healthy runtime required for Council recovery")
        try:
            path=self._council_path()
            if path is None:
                return dict(recovered=0,escalated=0)
            with CouncilAttemptStore(path,existing_only=True) as store:
                result=store._runtime_recover_all(now=self._clock())
            self.council_recovered_count+=result["recovered"]
            self.council_escalated_count+=result["escalated"]
            return result
        except BaseException:
            self._stop.set()
            self._faulted=True
            raise

    def _advisory_path(self):
        path=self._directory/ADVISORY_DB
        if not os.path.lexists(path):
            return None
        if path.is_symlink() or not path.is_file():
            raise ValueError("invalid local advisory database path")
        return path

    def _live_advisory_marker_pending(self):
        try:
            return launch_marker.live_pending(self.events.db)
        except BaseException:
            # Invalid or unreadable recovery state is not a recoverable
            # consent denial. Signal cancellation without trusting the DB.
            self._stop.set()
            self._faulted=True
            self._advisory_preview=None
            self._owner_review=None
            self._sam_consent=None
            raise

    def _advisory_pending(self):
        path=self._advisory_path()
        if path is None:
            return 0
        with AdvisoryAttemptStore(path,existing_only=True) as store:
            return store._runtime_pending(now=self._clock())

    def recover_advisory(self):
        """Reconcile ledger reservations under halted owner-thread/idle lock.

        The active synthetic supervisor must be collected before maintenance.
        The desktop additionally excludes unjournaled worker futures.
        """
        self._require_idle()
        if self._faulted or not self.is_set():
            raise PermissionError("halted healthy runtime required for advisory recovery")
        try:
            if self._live_advisory_marker_pending():
                raise PermissionError("advisory process cleanup unconfirmed; quarantine retained")
            path=self._advisory_path()
            if path is None:
                return dict(recovered=0,escalated=0)
            with AdvisoryAttemptStore(path,existing_only=True) as store:
                result=store._runtime_recover_all(now=self._clock())
            self.advisory_recovered_count+=result["recovered"]
            self.advisory_escalated_count+=result["escalated"]
            return result
        except BaseException:
            self._stop.set()
            self._faulted=True
            raise

    def advisory_process_pending(self):
        """Owner-only observation of an outstanding synthetic supervisor."""
        self._require_owner()
        return self._advisory_job is not None

    def _advisory_fault(self, *, uncertain=False):
        if not self.is_set():
            try:
                self.set()
            except BaseException:
                self._stop.set()
                self._faulted=True
        if uncertain:
            self._faulted=True

    def _advisory_history_snapshot(self,plan_id,entries_json):
        """Reconstruct the pin from owner-held declarations and fresh local stores."""
        import json
        from .operator_scenarios import OperatorScenario
        from .quote_history_store import local_history_action
        from .council_history_context import build_council_history_context
        from .advisory_history_pin import build_history_pin
        entries=json.loads(entries_json)
        council=ScenarioCouncil(self._directory,halt_check=self.is_set,clock=self._clock)
        operator=OperatorScenario(self._directory,halt_check=self.is_set,clock=self._clock)
        latest=None

        def permit():
            self._require_owner()
            if self._faulted or self.is_set():
                raise PermissionError("advisory history halted or faulted")

        def inspect():
            nonlocal latest
            latest=council.inspect(plan_id)
            return latest

        context=build_council_history_context(plan_id,limit=8,confirmed=True,
            inspect=inspect,compare=lambda:operator.quote_compare(plan_id,entries,confirmed=True),
            read_history=lambda:local_history_action(self._directory,"list",plan_id,permit=permit),
            permit=permit,clock=self._clock)
        pin=build_history_pin(context,latest,halted=self.is_set())
        permit()
        return latest,pin

    def prepare_advisory_process(self,plan_id,*,history_entries=None):
        """Owner-only, one-use in-memory consent preview; no ledger or child created."""
        self._require_idle()
        self._advisory_preview=None
        self._reserve_local_action(Action.RESEARCH_LOCAL)
        try:
            return self._prepare_advisory_preview(plan_id, history_entries=history_entries)
        finally:
            self._advisory_active=False

    def _prepare_advisory_preview(self, plan_id, *, history_entries):
        if self._faulted or self.is_set():
            raise PermissionError("Advisory unavailable while halted or faulted")
        if self._live_advisory_marker_pending() or self._council_pending() or self._advisory_pending():
            raise PermissionError("outstanding reservation requires halted recovery")
        entries_json=None
        history_pin=None
        if history_entries is None:
            original=ScenarioCouncil(self._directory,halt_check=self.is_set,
                                     clock=self._clock).inspect(plan_id)
        else:
            from .local_advisory import _json, MAX_REQUEST_BYTES
            from .quote_comparison import MAX_QUOTES
            if type(history_entries) is not list or not 2<=len(history_entries)<=MAX_QUOTES:
                raise ValueError("bounded staged RFQ declarations required")
            entries_json=_json(history_entries)
            if len(entries_json.encode("ascii"))>MAX_REQUEST_BYTES:
                raise ValueError("staged RFQ declarations exceed byte budget")
            # Freeze the selected declarations; do not transmit them to the child.
            original,history_pin=self._advisory_history_snapshot(plan_id,entries_json)
        path=self._advisory_path()
        budget=dict(state="NOT_STARTED",attempts_used=0,next_attempt=1)
        if path is not None:
            with AdvisoryAttemptStore(path,existing_only=True) as store:
                budget=store.preview_budget(plan_id,halted=self.is_set())
        if budget["next_attempt"] is None or self.is_set():
            raise PermissionError("advisory attempt unavailable")
        from .advisory_process import FIXTURE_MODEL_SHA256
        from .local_advisory import build_request
        # Validate the complete bounded request before offering consent.
        history_kwargs={} if history_pin is None else {"history_pin":history_pin}
        build_request(original,FIXTURE_MODEL_SHA256,budget["next_attempt"],
                      now=self._clock(),approved=True,halted=self.is_set(),**history_kwargs)
        preview_id=uuid4().hex
        revision=self._read()["revision"]
        preview=dict(preview_id=preview_id,plan_id=plan_id,next_attempt=budget["next_attempt"],
                     snapshot_sha256=original["snapshot_sha256"],synthetic_only=True,
                     external_authority=False,dispatch_enabled=False)
        if history_pin is not None:
            preview["history_pin"]=dict(history_pin)
        # Publish consent only while the reservation is still locally available.
        # No disk I/O or model execution while holding the cancellation lock.
        with self._halt_lock:
            if self._faulted or self.is_set():
                raise PermissionError("advisory preview withheld after halt")
            self._advisory_preview=(preview_id,original,budget["next_attempt"],revision,
                                    entries_json,history_pin)
        return preview

    def start_prepared_advisory_process(self,plan_id,preview_id,*,confirmed=None):
        """Consume exactly one owner-held preview; no automatic retries."""
        self._require_idle()
        prepared=self._advisory_preview
        self._advisory_preview=None
        if (confirmed is not True or type(preview_id) is not str or prepared is None
                or preview_id!=prepared[0] or plan_id!=prepared[1]["plan_id"]
                or self._faulted or self.is_set() or self._read()["revision"]!=prepared[3]):
            raise PermissionError("fresh explicit synthetic advisory consent required")
        return self._start_advisory_process(plan_id,confirmed=True,prepared=prepared)

    def start_advisory_process(self,plan_id,*,confirmed=None):
        """Trusted headless diagnostic path; native controls must use a preview."""
        self._require_idle()
        self._advisory_preview=None
        return self._start_advisory_process(plan_id,confirmed=confirmed,prepared=None)

    def _start_advisory_process(self,plan_id,*,confirmed,prepared):
        """Reserve one fixed synthetic advisory attempt, never actual inference."""
        self._require_idle()
        if self._faulted or self.is_set():
            raise PermissionError("Advisory unavailable while halted or faulted")
        if confirmed is not True:
            raise PermissionError("explicit local advisory confirmation required")
        from .advisory_process import FIXTURE_MODEL_SHA256, DEFAULT_PARENT_MS, _supervise
        # Preserve the launch marker's existing fail-closed recovery semantics.
        if self._live_advisory_marker_pending():
            self._advisory_fault()
            raise PermissionError("previous advisory cleanup unconfirmed")
        self._reserve_local_action(Action.RESEARCH_LOCAL)
        armed=False
        try:
            if self._live_advisory_marker_pending():
                raise PermissionError("previous advisory cleanup unconfirmed")
            if self._council_pending() or self._advisory_pending():
                raise PermissionError("outstanding reservation requires halted recovery")
            entries_json=None if prepared is None else prepared[4]
            history_pin=None
            if entries_json is None:
                original=ScenarioCouncil(self._directory,halt_check=self.is_set,
                                         clock=self._clock).inspect(plan_id)
            else:
                from .advisory_history_pin import match_history_pins
                original,history_pin=self._advisory_history_snapshot(plan_id,entries_json)
                match_history_pins(prepared[5],history_pin)
            if self.is_set():
                raise PermissionError("advisory halted before reservation")
            expected_attempt=None
            if prepared is not None:
                from .advisory_current_scope import _compare_scope, _stamp
                before=prepared[1]
                _compare_scope(before,original,created=_stamp(before["evaluated_at"]),now=self._clock())
                expected_attempt=prepared[2]
            path=self._advisory_path()
            with AdvisoryAttemptStore(path or self._directory/ADVISORY_DB,
                                      existing_only=path is not None) as store:
                history_kwargs={} if history_pin is None else {"history_pin":history_pin}
                reserved=store.reserve(original,FIXTURE_MODEL_SHA256,now=self._clock(),
                                       approved=True,halted=self.is_set(),expected_attempt=expected_attempt,
                                       **history_kwargs)
            self._advisory_reservation=(original,reserved,entries_json,history_pin)
            # Commit BEFORE even submitting the worker. Crash between marker
            # and launch is intentionally a conservative false-positive hold.
            launch_marker.arm(self.events.db,reserved["ticket"]["reservation_id"])
            armed=True
            self._advisory_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix="advisory-fixture")
            self._advisory_job=self._advisory_executor.submit(
                _supervise,reserved["request"],halt_check=self.is_set,timeout_ms=DEFAULT_PARENT_MS)
            display_ticket=dict(reserved["ticket"],external_authority=False)
            if history_pin is not None:
                display_ticket["history_pin"]=dict(history_pin)
            return display_ticket
        except BaseException:
            self._advisory_fault(uncertain=armed)
            if self._advisory_executor is not None:
                self._advisory_executor.shutdown(wait=True,cancel_futures=True)
            self._advisory_executor=None
            self._advisory_job=None
            self._advisory_reservation=None
            self._advisory_active=False
            raise

    def _collect_advisory_process(self,*,wait):
        self._require_owner()
        job=self._advisory_job
        if job is None:
            raise PermissionError("no reserved advisory process")
        if not wait and not job.done():
            return None
        from .advisory_process import ProcessDenied, _require_fixture_completion
        cleanup_confirmed=False
        try:
            original,reserved,entries_json,history_pin=self._advisory_reservation
            token=reserved["ticket"]["reservation_id"]
            try:
                report=job.result()
            except ProcessDenied as exc:
                self._advisory_executor.shutdown(wait=True,cancel_futures=True)
                # Only these known supervisor exits establish either no launch
                # or a successful finally-cleanup. Unknown and start/identity
                # failures remain quarantined, even if the thread has joined.
                if exc.reason in ("HALTED_OR_UNKNOWN","WORKER_DEADLINE",
                                  "WORKER_EXIT_FAILED","RESULT_SIZE","INVALID_RESPONSE"):
                    launch_marker.clear(self.events.db,token)
                    cleanup_confirmed=True
                raise
            # A future becoming done is not enough: join its supervisor before
            # checking fresh scope or passing the ledger's worker_drained flag.
            self._advisory_executor.shutdown(wait=True,cancel_futures=True)
            # Keep the durable marker if the supervisor cannot confirm a
            # successful, synthetic-only exit, even with valid reply bytes.
            _require_fixture_completion(report,reserved["request"])
            launch_marker.clear(self.events.db,token)
            cleanup_confirmed=True
            if self.is_set():
                raise PermissionError("advisory result withheld after halt")
            plan_id=reserved["ticket"]["plan_id"]
            history_kwargs={}
            if entries_json is None:
                current=ScenarioCouncil(self._directory,halt_check=self.is_set,
                                        clock=self._clock).inspect(plan_id)
            else:
                # The supervisor joined and the marker cleared. Reconstruct from
                # local RFQ and receipt stores, never from child-supplied state.
                current,current_pin=self._advisory_history_snapshot(plan_id,entries_json)
                history_kwargs=dict(history_pin=history_pin,current_history_pin=current_pin)
            if self.is_set():
                raise PermissionError("advisory halted before completion")
            path=self._advisory_path()
            if path is None:
                raise ValueError("advisory reservation database missing")
            with AdvisoryAttemptStore(path,existing_only=True) as store:
                result=store.complete_current(reserved["ticket"],reserved["request"],
                    original,current,report["response"],now=self._clock(),
                    approved=True,halted=self.is_set(),worker_drained=True,**history_kwargs)
            if self.is_set():
                raise PermissionError("advisory result withheld after halt")
            return result
        except BaseException:
            self._advisory_fault(uncertain=not cleanup_confirmed)
            raise
        finally:
            self._advisory_executor.shutdown(wait=True,cancel_futures=True)
            self._advisory_executor=None
            self._advisory_job=None
            self._advisory_reservation=None
            self._advisory_active=False

    def poll_advisory_process(self):
        """Nonblocking owner collection; None means still reserved."""
        return self._collect_advisory_process(wait=False)

    def drain_advisory_process(self):
        """Halted shutdown collection, with no result publication or replay."""
        self._require_owner()
        if not self.is_set():
            raise PermissionError("halt before draining advisory process")
        if self._advisory_job is None:
            return
        try:
            self._collect_advisory_process(wait=True)
        except Exception:
            if self._advisory_job is not None:
                raise

    def _reserve_local_action(self, action):
        """Linearize local workflow reservation with the halt signal.

        Disk inspection stays outside the signal lock. A reservation is not a
        commit permit: already admitted work remains cooperatively cancellable.
        """
        slots = {Action.EVALUATE: '_council_active', Action.DRAFT: '_operator_active',
                 Action.SIMULATE: '_browser_active', Action.RESEARCH_LOCAL: '_advisory_active'}
        if type(action) is not Action or action not in slots:
            raise PermissionError('unsupported local reservation')
        self._require_idle()
        with self._halt_lock:
            generation = self._halt_generation
            if self._faulted or self.is_set():
                raise PermissionError('local action unavailable')
        state = self.status()
        if (state['state'] != 'offline_ready'
                or state['advisory_cleanup_unconfirmed'] is not False):
            raise PermissionError('local action unavailable')
        self._require_idle()
        with self._halt_lock:
            if (self._closed or self._faulted or self._halt_generation != generation
                    or self._council_active or self._operator_active
                    or self._browser_active or self._advisory_active
                    or not decide(action, halted=self.is_set()).allowed):
                raise PermissionError('local action unavailable')
            setattr(self, slots[action], True)

    def council_action(self,action,plan_id):
        """Explicit owner-thread local action for an exact saved scenario.

        This is a trusted desktop facade, not an arbitrary agent callback.
        The desktop must additionally exclude any unjournaled worker future.
        """
        self._require_idle()
        if self._faulted or self.is_set():
            raise PermissionError("Council unavailable while halted or faulted")
        if type(action) is not str or action not in ("inspect","register","run_once","history","advisory_status","scout_evidence"):
            raise ValueError("unsupported Council action")
        self._reserve_local_action(Action.EVALUATE)
        try:
            adapter=ScenarioCouncil(self._directory,halt_check=self.is_set,clock=self._clock)
            operations={"inspect":adapter.inspect,"register":adapter.register,
                        "run_once":adapter.run_once,"history":adapter.history}
            if action=="run_once" and self._council_pending():
                self.set()
                raise PermissionError("outstanding Council reservation requires halted recovery")
            if action == "scout_evidence":
                result = adapter.scout_evidence(plan_id)
            elif action=="advisory_status":
                snapshot=adapter.inspect(plan_id)
                path=self._advisory_path()
                budget=dict(state="NOT_STARTED",attempts_used=0,next_attempt=1)
                if path is not None:
                    with AdvisoryAttemptStore(path,existing_only=True) as store:
                        budget=store.preview_budget(plan_id,halted=self.is_set())
                result=dict(budget,plan_id=snapshot["plan_id"],task_id=snapshot["task_id"],
                    historical_only=True,current_decision=False,independently_verified=False,
                    dispatch_enabled=False,external_authority=False,execution_eligible=False,
                    commercial_facts_verified=False,release_eligible=False)
            else:
                result=operations[action](plan_id)
            if self.is_set():
                raise PermissionError("Council result withheld after halt")
            return result
        except BaseException:
            # A failed review may have reserved an attempt. Do not allow a
            # subsequent call to silently dispatch another until recovery.
            if action=="run_once" and not self.is_set():
                try:
                    if self._council_pending():
                        self.set()
                except BaseException:
                    self._stop.set()
                    self._faulted=True
            raise
        finally:
            self._council_active=False


    def council_corporate_plans(self, *, preview, compiled_path, confirmed=None):
        """Compatibility identity-only view of the scoped display discovery."""
        return tuple(row.plan_id for row in self.council_corporate_plan_summaries(
            preview=preview, compiled_path=compiled_path, confirmed=confirmed))

    def council_corporate_plan_summaries(self, *, preview, compiled_path, confirmed=None):
        """List bounded saved plan summaries for the exact current local corporate scope.

        Discovery is historical only. No plan is selected or approved here;
        the existing corporate context review must independently revalidate.
        """
        self._require_idle()
        if confirmed is not True or self._faulted or self.is_set():
            raise PermissionError("explicit offline plan discovery consent required")
        from hashlib import sha256
        from .atlas_sec_candidate import CandidatePreview, prepare_candidate_preview
        from .cf_compiled_scope import PUBLISHER, SOURCE, link_cf_compiled_scope
        from .corporate_plan_summary import summarize_saved_plan
        from .cf_search import notice_url
        from .checklist_store import context_for
        from .deliverable_files import read_selected_csv
        from .digital_deliverable import JSON_SOURCE
        from .lead_store import LeadStore, _now
        from .local_import import _parse_manifest
        from .ocds_snapshots import select_snapshots
        from .opportunity_archive import OpportunityArchive
        from .owner_profile import ProfileStore
        from .scenario_evidence import ASSUMPTION_FIELDS, ScenarioEvidenceStore
        from .scout import _opportunity_key

        if type(preview) is not CandidatePreview or preview != prepare_candidate_preview(
                preview.receipt, preview.report, preview.declared_cik,
                preview.qualification, preview.declaration_sha256):
            raise ValueError("ATLAS_CANDIDATE_PREVIEW_INVALID")
        self._reserve_local_action(Action.EVALUATE)
        try:
            def permit():
                self._require_owner()
                if self._faulted or self.is_set():
                    raise PermissionError("corporate plan discovery halted or faulted")

            def halted():
                permit()
                return False

            def recall():
                permit()
                now = _now(self._clock())
                raw = read_selected_csv(compiled_path, halted=False,
                                        halt_check=halted, source_format=JSON_SOURCE)
                receipt = preview.receipt
                if sha256(raw).hexdigest() != receipt.manifest_sha256:
                    raise ValueError("corporate manifest changed")
                publisher, url, _, releases = _parse_manifest(raw, now)
                if publisher != PUBLISHER or url != preview.qualification.evidence.source_url:
                    raise ValueError("unsupported corporate plan source")
                matches = [r for r in select_snapshots(publisher, releases)
                           if notice_url(r["id"]) == url]
                if len(matches) != 1:
                    raise ValueError("ambiguous corporate plan release")
                key = _opportunity_key(SOURCE, matches[0]["id"])
                with ProfileStore.open_read_only(self._directory / "owner-profile.sqlite3") as profiles:
                    owner = profiles.load(halted=False)
                if owner is None:
                    raise ValueError("current declared owner profile required")
                permit()
                path = self._directory / "scout-leads.sqlite3"
                with LeadStore.open_read_only(path) as leads:
                    with OpportunityArchive.open_read_only(self._directory / "archive.sqlite3") as archive:
                        rows = leads.browse(now=now, source=SOURCE, lead_key=key,
                                            profile=owner, limit=1, halted=False)["leads"]
                        if len(rows) != 1:
                            raise ValueError("corporate plan observation unavailable")
                        context = context_for(rows[0])
                        link_cf_compiled_scope(raw=raw, manifest_sha256=receipt.manifest_sha256,
                            scout_key=key, scout_sha256=context["observation_sha256"],
                            compiled_key=receipt.opportunity_key,
                            compiled_sha256=receipt.observation_sha256,
                            lead_store=leads, archive=archive, now=now,
                            confirmed=True, halt_check=halted)
                permit()
                with ScenarioEvidenceStore.open_read_only(path) as scenarios:
                    # One read snapshot for scope, saved inputs and recorded reference counts.
                    with scenarios._transaction(halted=False, halt_check=halted):
                        scenarios._current(context, owner, now, False)
                        rows = scenarios.list(context, limit=100, halted=False)
                        if any(_timestamp(row["created_at"]) > now for row in rows):
                            raise ValueError("corporate plan discovery predates saved plan")
                        has_refs = scenarios.db.execute(
                            "SELECT 1 FROM sqlite_master WHERE type='table' "
                            "AND name='scout_assumption_evidence_v1'").fetchone() is not None
                        result = []
                        for row in rows:
                            permit()
                            coverage = None
                            if has_refs:
                                grouped = scenarios._references(row, now)
                                coverage = (sum(bool(items) for items in grouped.values()),
                                            len(ASSUMPTION_FIELDS))
                            result.append(summarize_saved_plan(row, reference_coverage=coverage))
                        summaries = tuple(result)
                permit()
                return context, summaries

            first = recall()
            if recall() != first:
                raise ValueError("corporate plan scope changed during discovery")
            permit()
            return first[1]
        finally:
            self._council_active = False

    def council_corporate_context(self, plan_id, *, preview, supplier_key,
                                  compiled_path, declaration_path, confirmed=None):
        """Owner-thread local evidence handoff; no acquisition or Council attempt.

        The desktop must also exclude unjournaled worker futures. Inputs are
        transient owner selections, not agent-provided authority or storage paths.
        """
        self._require_idle()
        if confirmed is not True or self._faulted or self.is_set():
            raise PermissionError("explicit offline corporate context consent required")
        from .atlas_sec_candidate import (CandidatePreview, confirm_candidate_preview,
                                          prepare_candidate_preview)
        from .atlas_workspace import review_selected_correlation
        from .cf_compiled_scope import link_cf_compiled_scope
        from .council_corporate_context import build_council_corporate_context
        from .deliverable_files import read_selected_csv
        from .digital_deliverable import JSON_SOURCE
        from .lead_store import LeadStore
        from .opportunity_archive import OpportunityArchive

        if type(preview) is not CandidatePreview:
            raise ValueError("exact corporate candidate preview required")
        lead_path = self._directory / "scout-leads.sqlite3"
        archive_path = self._directory / "archive.sqlite3"
        profile_path = self._directory / "owner-profile.sqlite3"
        for path in (lead_path, archive_path, profile_path):
            if path.is_symlink() or not path.is_file():
                raise ValueError("existing local corporate context stores required")

        # Reject noncanonical selections before opening either evidence store.
        # The subsequent confirmation still independently rereads both files.
        canonical = prepare_candidate_preview(preview.receipt, preview.report,
            preview.declared_cik, preview.qualification, preview.declaration_sha256)
        if (preview != canonical or type(supplier_key) is not str
                or supplier_key not in canonical.supplier_keys):
            raise ValueError("ATLAS_CANDIDATE_PREVIEW_INVALID")

        self._reserve_local_action(Action.EVALUATE)
        try:
            latest = None

            def permit():
                self._require_owner()
                if self._faulted or self.is_set():
                    raise PermissionError("corporate context halted or faulted")

            def halted():
                permit()
                return False

            council = ScenarioCouncil(self._directory, halt_check=halted, clock=self._clock)

            def inspect():
                nonlocal latest
                permit()
                latest = council.inspect_read_only(plan_id)
                return latest

            def review_link():
                permit()
                if latest is None:
                    raise ValueError("fresh Council inspection required")
                context = latest["context"]
                receipt = preview.receipt
                raw = read_selected_csv(compiled_path, halted=False, halt_check=halted,
                                        source_format=JSON_SOURCE)
                with LeadStore.open_read_only(lead_path) as leads:
                    with OpportunityArchive.open_read_only(archive_path) as archive:
                        return link_cf_compiled_scope(raw=raw,
                            manifest_sha256=receipt.manifest_sha256,
                            scout_key=context["lead_key"],
                            scout_sha256=context["observation_sha256"],
                            compiled_key=receipt.opportunity_key,
                            compiled_sha256=receipt.observation_sha256,
                            lead_store=leads, archive=archive, now=self._clock(),
                            confirmed=True, halt_check=halted)

            def review_attachment():
                permit()
                return confirm_candidate_preview(preview, supplier_key,
                    read_qualification=lambda **kw: review_selected_correlation(
                        compiled_path, declaration_path, compiled_archive_path=archive_path, **kw),
                    compiled_archive_path=archive_path, approved=True,
                    halt_check=halted, clock=self._clock)

            result = build_council_corporate_context(plan_id, confirmed=True,
                inspect=inspect, review_attachment=review_attachment,
                review_link=review_link, permit=permit, clock=self._clock)
            permit()
            return result
        finally:
            self._council_active = False

    def council_corporate_inquiry(self, plan_id, *, preview, supplier_key,
                                  compiled_path, declaration_path, confirmed=None):
        """Prepare an internal inquiry from freshly reread evidence, not an RFQ or send."""
        from .corporate_inquiry import prepare_corporate_inquiry
        from .governor import Action, decide

        def permit():
            self._require_idle()
            if (confirmed is not True or self._faulted
                    or not decide(Action.DRAFT, halted=self.is_set()).allowed):
                raise PermissionError("explicit offline inquiry consent required")

        permit()
        context = self.council_corporate_context(plan_id, preview=preview,
            supplier_key=supplier_key, compiled_path=compiled_path,
            declaration_path=declaration_path, confirmed=True)
        permit()
        result = prepare_corporate_inquiry(context, plan_id=plan_id, supplier_key=supplier_key)
        permit()
        return result

    def council_corporate_correspondence(self, plan_id, *, preview, supplier_key,
                                         compiled_path, declaration_path, draft_id,
                                         recipient_id, confirmed=None):
        """Read-only exact local linkage, never a sent or authenticated message."""
        return self._council_corporate_history(plan_id, preview=preview,
            supplier_key=supplier_key, compiled_path=compiled_path,
            declaration_path=declaration_path, draft_id=draft_id,
            recipient_id=recipient_id, confirmed=confirmed, discover=False)

    def council_corporate_correspondence_candidates(self, plan_id, *, preview,
            supplier_key, compiled_path, declaration_path, confirmed=None):
        """Discover bounded held local links; never select or authorize a recipient."""
        return self._council_corporate_history(plan_id, preview=preview,
            supplier_key=supplier_key, compiled_path=compiled_path,
            declaration_path=declaration_path, draft_id=None,
            recipient_id=None, confirmed=confirmed, discover=True)

    def _council_corporate_history(self, plan_id, *, preview, supplier_key,
            compiled_path, declaration_path, draft_id, recipient_id, confirmed, discover):
        from hashlib import sha256
        import json
        from .atlas import normalize_party
        from .atlas_workspace import parse_correlation_declarations
        from .corporate_correspondence_link import link_history
        from .corporate_history_discovery import discover_history
        from .corporate_inquiry import prepare_corporate_inquiry
        from .deliverable_files import read_selected_csv
        from .digital_deliverable import JSON_SOURCE
        from .governor import Action, decide
        from .operator_drafts import _hash
        from .operator_scenarios import OperatorScenario, supplier_digest

        def active():
            self._require_owner()
            if (confirmed is not True or self._faulted
                    or not decide(Action.DRAFT, halted=self.is_set()).allowed):
                raise PermissionError("explicit offline correspondence review required")

        def permit():
            self._require_idle()
            active()

        def halted():
            active()
            return False

        def recall():
            permit()
            self._reserve_local_action(Action.DRAFT)
            try:
                adapter = OperatorScenario(self._directory, halt_check=halted,
                                           clock=self._clock)
                if discover:
                    return discover_history(adapter, inquiry=inquiry,
                        observation_sha256=context["corporate"]["scout_sha256"],
                        supplier_profile_sha256=supplier_digest(party),
                        supplier_name=party.name, review_scope_sha256=review_scope_sha256)
                return adapter.correspondence_snapshot(plan_id, draft_id, recipient_id)
            finally:
                self._operator_active = False

        permit()
        for identity in (plan_id, supplier_key):
            _hash(identity)
        if not discover:
            _hash(draft_id)
            _hash(recipient_id)
        before = None if discover else recall()
        context = self.council_corporate_context(plan_id, preview=preview,
            supplier_key=supplier_key, compiled_path=compiled_path,
            declaration_path=declaration_path, confirmed=True)
        permit()
        inquiry = prepare_corporate_inquiry(context, plan_id=plan_id,
                                            supplier_key=supplier_key)

        # Fresh Council snapshots include evaluation time in their digests. Bind
        # the selection to stable economic/evidence scope and corporate facts.
        review_scope_sha256 = sha256(json.dumps(
            [context['current_scope_sha256'], context['corporate']], sort_keys=True,
            ensure_ascii=True, separators=(',', ':')).encode('ascii')).hexdigest()

        def declaration():
            permit()
            raw = read_selected_csv(declaration_path, halted=False,
                                    halt_check=halted, source_format=JSON_SOURCE)
            if sha256(raw).hexdigest() != context["corporate"]["declaration_sha256"]:
                raise ValueError("corporate supplier declaration changed")
            data = parse_correlation_declarations(raw)
            if type(data["suppliers"]) is not list or not 1 <= len(data["suppliers"]) <= 100:
                raise ValueError("invalid corporate supplier declarations")
            parties = [normalize_party(row) for row in data["suppliers"]]
            selected = [party for party in parties if party.key == supplier_key]
            if len(selected) != 1 or "supplier" not in selected[0].roles:
                raise ValueError("exact declared supplier required")
            permit()
            return selected[0]

        party = declaration()
        if discover:
            before = recall()
        current = recall()
        if before != current or declaration() != party:
            raise ValueError("correspondence scope changed; review again")
        if discover:
            permit()
            return current
        result = link_history(inquiry=inquiry,
            observation_sha256=context["corporate"]["scout_sha256"],
            supplier_profile_sha256=supplier_digest(party), supplier_name=party.name,
            draft_id=draft_id, recipient_id=recipient_id, snapshot=current,
            review_scope_sha256=review_scope_sha256)
        permit()
        return result

    def operator_action(self,action,plan_id,**inputs):
        """Fixed local draft operations, owner thread only; no recipient dispatch."""
        self._require_idle()
        if self._faulted or self.is_set():
            raise PermissionError("Operator unavailable while halted or faulted")
        fields={"prepare":{"supplier","region","items"},"save":{"supplier","region","items"},
                "save_reviewed":{"supplier","region","items","expected_draft_id","confirmed"},
                "history":{"draft_id"},"history_list":{"limit"}, "scout_evidence":{"draft_id"},
                "acknowledge":{"draft_id","supplier","confirmed"},
                "recipient_preview":{"draft_id","supplier","recipient","evidence_path"},
                "recipient_save":{"draft_id","supplier","recipient","evidence_path","expected_recipient_id","confirmed"},
                "recipient_history":{"draft_id","limit"},
                "recipient_evidence":{"draft_id","recipient_id","evidence_path","confirmed"},
                "thread_history":{"draft_id","recipient_id"},
                "thread_scout":{"draft_id","recipient_id","expected_head","event_sha256"},
                "thread_evidence":{"draft_id","recipient_id","expected_head","event_sha256",
                                   "evidence_path","confirmed"},
                "quote_compare":{"entries","confirmed"},
                "followup_retain":{"draft_id","recipient_id","expected","confirmed"},
                "followup_recall":{"draft_id","recipient_id","expected","confirmed"},
                "followup_forget":{"draft_id","recipient_id","expected","confirmed"},
                "thread_open":{"draft_id","recipient_id","supplier","confirmed"},
                "thread_append":{"draft_id","recipient_id","supplier","kind","evidence_path","expected_head","expected_evidence","confirmed"}}
        if type(action) is not str or action not in fields or set(inputs)!=fields[action]:
            raise ValueError("unsupported Operator action or inputs")
        if action in ("followup_retain","followup_recall","followup_forget"):
            if inputs["confirmed"] is not True:
                raise PermissionError("explicit local archive confirmation required")
            return self._followup_archive_action(action.removeprefix("followup_"),plan_id,**inputs)
        from .operator_scenarios import OperatorScenario
        self._reserve_local_action(Action.DRAFT)
        try:
            adapter=OperatorScenario(self._directory,halt_check=self.is_set,clock=self._clock)
            operations={"prepare":adapter.prepare,"save":adapter.save,"save_reviewed":adapter.save_reviewed,
                        "history":adapter.history,"history_list":adapter.history_list,
                        "scout_evidence":adapter.scout_evidence,
                        "acknowledge":adapter.acknowledge,
                        "recipient_preview":adapter.recipient_preview,"recipient_save":adapter.recipient_save,
                        "recipient_history":adapter.recipient_history,
                        "recipient_evidence":adapter.recipient_evidence,
                        "thread_evidence":adapter.thread_evidence,
                        "thread_scout":adapter.thread_scout,
                        "thread_history":adapter.thread_history,"thread_open":adapter.thread_open,
                        "quote_compare":adapter.quote_compare,
                        "thread_append":adapter.thread_append}
            policies = {
                "thread_evidence": (Action.DRAFT, Action.RESEARCH_LOCAL),
                "scout_evidence": (Action.DRAFT, Action.RESEARCH_LOCAL, Action.EVALUATE),
                "thread_scout": (Action.DRAFT, Action.RESEARCH_LOCAL, Action.EVALUATE),
            }.get(action, ())
            for policy in policies:
                self._require_offline_policy(policy)
            result=operations[action](plan_id,**inputs)
            for policy in reversed(policies):
                self._require_offline_policy(policy)
            if self.is_set():
                raise PermissionError("Operator result withheld after halt")
            return result
        finally:
            self._operator_active=False

    def _followup_archive_action(self,action,plan_id,*,draft_id,recipient_id,expected,confirmed):
        """Owner-thread serialized retention with fresh saved correspondence scope."""
        self._require_idle()
        if self._faulted or self.is_set() or confirmed is not True:
            raise PermissionError("Operator archive unavailable or unconfirmed")
        from .operator_scenarios import OperatorScenario
        from .correspondence_workspace import preview_followup_snapshot
        from .diplomat_archive import DraftArchive
        from .runtime_followup import run_followup_action
        self._reserve_local_action(Action.DRAFT)
        try:
            def permit():
                self._require_owner()
                if self._faulted or self.is_set() or not self._operator_active:
                    raise PermissionError("Operator archive halted or faulted")
            adapter=OperatorScenario(self._directory,halt_check=self.is_set,clock=self._clock)
            def scope():
                draft,recipient=adapter._thread_scope(plan_id,draft_id,recipient_id)
                return draft["draft_id"],recipient["recipient_id"]
            def preview():
                value=adapter.correspondence_snapshot(plan_id,draft_id,recipient_id)
                return preview_followup_snapshot(value["draft"],value["recipient"],value["thread"])
            permit()
            result=run_followup_action(DraftArchive(self._directory),action,draft_id,recipient_id,
                expected=expected,confirmed=confirmed,preview=preview,scope=scope,permit=permit,
                now=self._clock())
            permit()
            return result
        finally:
            self._operator_active=False

    def knowledge_action(self,action,plan_id,*,role,confirmed=None,**inputs):
        """Trusted owner-only candidate memory for a current saved plan.

        Role is a declared workflow, not authenticated agent identity. The
        desktop must also exclude unjournaled worker futures. This is not a
        model tool; no automatic training or external authority is granted.
        """
        self._require_idle()
        if self._faulted or self.is_set() or confirmed is not True:
            raise PermissionError("Knowledge unavailable or unconfirmed")
        from .knowledge_broker import run_knowledge_action
        from .shared_knowledge import KnowledgeVault
        self._reserve_local_action(Action.DRAFT)
        try:
            def permit():
                self._require_owner()
                if self._faulted or self.is_set() or not self._operator_active:
                    raise PermissionError("Knowledge halted or faulted")
            adapter=ScenarioCouncil(self._directory,halt_check=self.is_set,clock=self._clock)
            def current_scope():
                return adapter.inspect_read_only(plan_id)["plan_id"]
            return run_knowledge_action(KnowledgeVault(self._directory),action,plan_id,
                role=role,confirmed=confirmed,permit=permit,current_scope=current_scope,
                now=self._clock(),**inputs)
        finally:
            self._operator_active=False

    def quote_history_action(self,action,plan_id,**inputs):
        """Owner-thread historical memory only; never current commercial authority.

        The desktop must also exclude unjournaled worker futures. A plan ID is
        a historical filter, not an authenticated tenant or a current RFQ.
        """
        self._require_idle()
        if self._faulted or self.is_set():
            raise PermissionError("Operator history unavailable while halted or faulted")
        fields={"list":set(),"retain":{"documents","confirmed"},
                "forget":{"receipt_ids","confirmed"},
                "recall":{"scope_sha256","limit"},
                "reviewed_recall":{"entries","limit","confirmed"},
                "council_recall":{"entries","limit","confirmed"}}
        if type(action) is not str or action not in fields or set(inputs)!=fields[action]:
            raise ValueError("unsupported Operator history action or inputs")
        from .quote_history_store import local_history_action
        from .quote_history_recall import build_recall, validate_recall_request
        if action=="recall":
            validate_recall_request(plan_id,inputs["scope_sha256"],inputs["limit"])
        self._reserve_local_action(Action.DRAFT)
        try:
            def permit():
                self._require_owner()
                if self._faulted or self.is_set():
                    raise PermissionError("Operator history halted or faulted")
            if action=="recall":
                rows=local_history_action(self._directory,"list",plan_id,permit=permit)
                result=build_recall(rows,plan_id,inputs["scope_sha256"],limit=inputs["limit"])
            elif action=="council_recall":
                from .operator_scenarios import OperatorScenario
                from .council_history_context import build_council_history_context
                council=ScenarioCouncil(self._directory,halt_check=self.is_set,clock=self._clock)
                adapter=OperatorScenario(self._directory,halt_check=self.is_set,clock=self._clock)
                result=build_council_history_context(plan_id,limit=inputs["limit"],
                    confirmed=inputs["confirmed"],inspect=lambda:council.inspect(plan_id),
                    compare=lambda:adapter.quote_compare(plan_id,inputs["entries"],confirmed=True),
                    read_history=lambda:local_history_action(self._directory,"list",plan_id,permit=permit),
                    permit=permit,clock=self._clock)
            elif action=="reviewed_recall":
                from .operator_scenarios import OperatorScenario
                from .quote_history_reviewed import review_scoped_recall
                adapter=OperatorScenario(self._directory,halt_check=self.is_set,clock=self._clock)
                result=review_scoped_recall(plan_id,limit=inputs["limit"],confirmed=inputs["confirmed"],
                    compare=lambda:adapter.quote_compare(plan_id,inputs["entries"],confirmed=True),
                    read_history=lambda:local_history_action(self._directory,"list",plan_id,permit=permit),
                    permit=permit)
            else:
                result=local_history_action(self._directory,action,plan_id,permit=permit,**inputs)
            permit()
            return result
        finally:
            self._operator_active=False

    def _csv_ready(self,confirmed):
        self._require_idle()
        if self._faulted or self.is_set():
            raise PermissionError("Operator unavailable while halted or faulted")
        if confirmed is not True:
            raise PermissionError("explicit local deliverable confirmation required")

    def _csv_snapshot(self,plan_id):
        if self._council_pending():
            self.set()
            raise PermissionError("outstanding Council reservation requires halted recovery")
        return ScenarioCouncil(self._directory,halt_check=self.is_set,
                               clock=self._clock).inspect(plan_id)

    def _csv_scoped(self,plan_id,raw,specification,*,snapshot=None,source_format="UTF8_CSV",operation="PRESERVE",right_raw=None):
        from .digital_deliverable import build_contract, produce_csv
        if snapshot is None:
            snapshot=self._csv_snapshot(plan_id)
        contract=build_contract(snapshot,specification,halted=self.is_set(),source_format=source_format,operation=operation)
        result=produce_csv(contract,raw,halted=self.is_set(),halt_check=self.is_set,right_raw=right_raw)
        current=self._csv_snapshot(plan_id)
        if build_contract(current,specification,halted=self.is_set(),source_format=source_format,operation=operation)!=contract:
            raise ValueError("deliverable scenario scope changed")
        if self.is_set():
            raise PermissionError("deliverable withheld after halt")
        return result

    def produce_csv_deliverable(self,plan_id,*,raw,specification,confirmed=None,source_format="UTF8_CSV",operation="PRESERVE",right_raw=None):
        """One explicit local, bounded work sample for an exact saved plan."""
        self._csv_ready(confirmed)
        self._reserve_local_action(Action.DRAFT)
        try:
            return self._csv_scoped(plan_id,raw,specification,source_format=source_format,operation=operation,right_raw=right_raw)
        finally:
            self._operator_active=False

    def produce_scoped_service_sample(self,plan_id,*,context,requirements,expected_scope,
                                      raw,confirmed=None,right_raw=None):
        """Explicit transient local sample from caller-supplied authorized bytes."""
        self._csv_ready(confirmed)
        self._reserve_local_action(Action.DRAFT)
        try:
            return self._scoped_service_sample(plan_id,context,requirements,expected_scope,
                                               raw=raw,right_raw=right_raw)
        finally:
            self._operator_active=False

    def preflight_scoped_service_files(self,plan_id,*,context,requirements,expected_scope):
        """Inspect the current saved plan before file selection; no file access or grant."""
        from .ranking_workspace import RankingWorkspace
        from .service_handoff import checked_review_route
        from .digital_deliverable import build_contract
        self._require_idle()
        if self._faulted or self.is_set():
            raise PermissionError("Operator unavailable while halted or faulted")
        self._reserve_local_action(Action.DRAFT)
        try:
            snapshot=self._csv_snapshot(plan_id)
            review=RankingWorkspace(self._directory,halt_check=self.is_set,
                clock=self._clock).review_requirements(context,requirements)
            source,operation=checked_review_route(review,expected_scope,snapshot["context"])
            contract=build_contract(snapshot,review["requirements_assessment"]["declared_input"]["specification"],
                halted=self.is_set(),source_format=source,operation=operation)
            if self.is_set():
                raise PermissionError("deliverable preflight withheld after halt")
            return dict(review_scope_sha256=expected_scope,
                        contract_sha256=contract["contract_sha256"],external_authority=False)
        finally:
            self._operator_active=False

    def preview_scoped_service_files(self,plan_id,*,context,requirements,expected_scope,
                                     source_path,right_source_path=None,confirmed=None):
        """Read only explicitly selected local files after fresh scoped preflight."""
        self._csv_ready(confirmed)
        self._reserve_local_action(Action.DRAFT)
        try:
            return self._scoped_service_sample(plan_id,context,requirements,expected_scope,
                file_paths=(source_path,right_source_path))
        finally:
            self._operator_active=False

    def export_scoped_service_files(self,plan_id,*,context,requirements,expected_scope,
                                    source_path,destination_path,expected_pins,
                                    right_source_path=None,confirmed=None):
        """Reproduce the exact reviewed sample and publish one new local CSV."""
        from .scoped_export import checked_export_pins, require_matching_pins
        from .deliverable_files import preview_pins, publish_new_csv
        self._csv_ready(confirmed)
        pinned=checked_export_pins(expected_pins)
        self._reserve_local_action(Action.DRAFT)
        try:
            result=self._scoped_service_sample(plan_id,context,requirements,expected_scope,
                file_paths=(source_path,right_source_path))
            if result["review_scope_sha256"]!=expected_scope or result["external_authority"] is not False:
                raise ValueError("SCOPED_PREVIEW_CHANGED")
            sample=result["sample"]
            pins=require_matching_pins(pinned,preview_pins(sample))
            publish_new_csv(destination_path,sample["artifact"],
                            halted=self.is_set(),halt_check=self.is_set)
            if self.is_set():
                raise PermissionError("halt after publication; inspect selected destination")
            return dict(pins,review_scope_sha256=expected_scope,exported=True,
                        buyer_accepted=False,external_authority=False)
        finally:
            self._operator_active=False

    def register_scoped_service_files(self,plan_id,*,context,requirements,expected_scope,
                                      source_path,artifact_path,expected_pins,
                                      right_source_path=None,confirmed=None):
        """Register one selected matching artifact with immutable Scout provenance."""
        from .scoped_export import checked_export_pins, require_matching_pins
        from .deliverable_files import preview_pins
        from .deliverable_obligations import ObligationStore, artifact_reference
        from .evidence import verify_reference
        from .ranking_workspace import RankingWorkspace
        from .service_handoff import checked_review_route
        from .scoped_provenance import build_provenance
        from .digital_deliverable import build_contract
        self._csv_ready(confirmed)
        pinned=checked_export_pins(expected_pins)
        self._reserve_local_action(Action.DRAFT)
        try:
            result=self._scoped_service_sample(plan_id,context,requirements,expected_scope,
                file_paths=(source_path,right_source_path))
            if result["review_scope_sha256"]!=expected_scope or result["external_authority"] is not False:
                raise ValueError("SCOPED_PREVIEW_CHANGED")
            sample=result["sample"]
            require_matching_pins(pinned,preview_pins(sample))
            match=verify_reference(artifact_path,artifact_reference(sample),
                                   halted=self.is_set(),halt_check=self.is_set)
            if match["byte_match"] is not True:
                raise ValueError("selected artifact does not match reviewed deliverable")
            # Revalidate after the artifact read. Do not store caller-supplied
            # review material or infer current authority from a historical pin.
            snapshot=self._csv_snapshot(plan_id)
            review=RankingWorkspace(self._directory,halt_check=self.is_set,clock=self._clock).review_requirements(context,requirements)
            source,operation=checked_review_route(review,expected_scope,snapshot["context"])
            if build_contract(snapshot,sample["contract"]["specification"],halted=self.is_set(),
                    source_format=source,operation=operation)!=sample["contract"]:
                raise ValueError("deliverable scenario scope changed")
            provenance=build_provenance(review,expected_scope,sample["contract"],sample["report"])
            path=self._directory/"operator-obligations.sqlite3"
            with ObligationStore(path,existing_only=os.path.lexists(path)) as store:
                return store.register(sample,now=self._clock(),confirmed=True,
                    halted=self.is_set(),halt_check=self.is_set,scout_review=provenance)
        finally:
            self._operator_active=False

    def _scoped_service_sample(self,plan_id,context,requirements,expected_scope,
                               *,raw=None,right_raw=None,file_paths=None):
        from .ranking_workspace import RankingWorkspace
        from .service_handoff import checked_review_route, checked_sample_inputs
        from .digital_deliverable import build_contract, _input, _right_input, DeliverableError
        workspace=RankingWorkspace(self._directory,halt_check=self.is_set,clock=self._clock)
        snapshot=self._csv_snapshot(plan_id)
        review=workspace.review_requirements(context,requirements)

        def recheck_review():
            current=workspace.review_requirements(context,requirements)
            checked_review_route(current,expected_scope,snapshot["context"])
            if self.is_set():
                raise PermissionError("deliverable withheld after halt")
            return current

        if file_paths is not None:
            from .deliverable_files import read_selected_csv
            source,operation=checked_review_route(review,expected_scope,snapshot["context"])
            source_path,right_path=file_paths
            if (operation=="RECONCILE")!=(right_path is not None):
                raise ValueError("EXACT_SELECTED_INPUT_COUNT_REQUIRED")
            # Validate the current saved-plan contract before touching a file.
            build_contract(snapshot,review["requirements_assessment"]["declared_input"]["specification"],
                halted=self.is_set(),source_format=source,operation=operation)
            raw=read_selected_csv(source_path,halted=self.is_set(),halt_check=self.is_set,source_format=source)
            # Revalidate after each read: never open the second input or parse
            # selected bytes against an already superseded or held review.
            review=recheck_review()
            if right_path is not None:
                right_raw=read_selected_csv(right_path,halted=self.is_set(),halt_check=self.is_set)
                review=recheck_review()
        inputs=checked_sample_inputs(review,expected_scope,snapshot["context"],raw,right_raw=right_raw)
        bound=inputs.pop("max_cell_chars")
        contract=build_contract(snapshot,halted=self.is_set(),**inputs)
        left=_input(contract,raw,self.is_set(),self.is_set)
        right=_right_input(contract,right_raw,self.is_set(),self.is_set)
        for rows in (left,right or {}):
            for values in rows.values():
                if self.is_set():
                    raise PermissionError("deliverable withheld after halt")
                if any(len(value)>bound for value in values):
                    raise DeliverableError("DECLARED_CELL_BOUND_EXCEEDED")
        result=self._csv_scoped(plan_id,raw,snapshot=snapshot,right_raw=right_raw,**inputs)
        # A stable historical scope alone does not validate the full current
        # envelope; reject invalid digests or verification claims at return.
        recheck_review()
        return dict(review_scope_sha256=expected_scope,sample=result,external_authority=False)

    def csv_file_action(self,action,plan_id,*,confirmed=None,**inputs):
        """Fixed local preview/export actions; no arbitrary callback or external dispatch."""
        self._csv_ready(confirmed)
        fields={"preview":{"source_path","columns","key_column","expected_rows"},
                "export":{"source_path","columns","key_column","expected_rows",
                          "destination_path","expected_contract","expected_report","expected_artifact"},
                "register":{"source_path","columns","key_column","expected_rows",
                            "artifact_path","expected_contract","expected_report","expected_artifact"}}
        source_format=inputs.get("source_format","UTF8_CSV")
        operation=inputs.get("operation","PRESERVE")
        if type(action) is not str or action not in fields:
            raise ValueError("unsupported CSV action or inputs")
        required=fields[action]|({"right_source_path","right_expected_rows"} if operation=="RECONCILE" else set())
        if not (required<=set(inputs)<=(required|{"source_format","operation"})):
            raise ValueError("unsupported CSV action or inputs")
        from .digital_deliverable import build_contract
        from .deliverable_files import read_selected_csv, publish_new_csv, preview_pins
        from .checklist_store import _hash
        from hashlib import sha256
        self._reserve_local_action(Action.DRAFT)
        try:
            snapshot=self._csv_snapshot(plan_id)
            if action in ("export","register"):
                for key in ("expected_contract","expected_report","expected_artifact"):
                    _hash(inputs[key])
            # Validate the declared schema and current source before file I/O.
            spec=dict(input_sha256="0"*64,columns=inputs["columns"],
                      key_column=inputs["key_column"],expected_rows=inputs["expected_rows"])
            if operation=="RECONCILE":
                spec.update(right_input_sha256="0"*64,right_expected_rows=inputs["right_expected_rows"])
            build_contract(snapshot,spec,halted=self.is_set(),source_format=source_format,operation=operation)
            raw=read_selected_csv(inputs["source_path"],halted=self.is_set(),halt_check=self.is_set,source_format=source_format)
            spec["input_sha256"]=sha256(raw).hexdigest()
            right_raw=None
            if operation=="RECONCILE":
                right_raw=read_selected_csv(inputs["right_source_path"],halted=self.is_set(),halt_check=self.is_set)
                spec["right_input_sha256"]=sha256(right_raw).hexdigest()
            result=self._csv_scoped(plan_id,raw,spec,snapshot=snapshot,source_format=source_format,operation=operation,right_raw=right_raw)
            if action=="preview":
                return result
            pins=preview_pins(result)
            if any(pins[key]!=inputs[key] for key in pins):
                raise ValueError("CSV preview changed; preview again before export")
            if action=="register":
                from .deliverable_obligations import ObligationStore, artifact_reference
                from .evidence import verify_reference
                match=verify_reference(inputs["artifact_path"],artifact_reference(result),
                                       halted=self.is_set(),halt_check=self.is_set)
                if match["byte_match"] is not True:
                    raise ValueError("selected artifact does not match reviewed deliverable")
                current=self._csv_snapshot(plan_id)
                if build_contract(current,spec,halted=self.is_set(),source_format=source_format,operation=operation)!=result["contract"]:
                    raise ValueError("deliverable scenario scope changed")
                path=self._directory/"operator-obligations.sqlite3"
                with ObligationStore(path,existing_only=os.path.lexists(path)) as store:
                    return store.register(result,now=self._clock(),confirmed=True,
                                          halted=self.is_set(),halt_check=self.is_set)
            publish_new_csv(inputs["destination_path"],result["artifact"],
                            halted=self.is_set(),halt_check=self.is_set)
            if self.is_set():
                raise PermissionError("halt after publication; inspect selected destination")
            return dict(pins,exported=True,report=result["report"],
                        buyer_accepted=False,external_authority=False)
        finally:
            self._operator_active=False

    def csv_obligation_action(self,action,plan_id,*,confirmed=None,**inputs):
        """Historical obligation review and evidence notes, not current buyer acceptance."""
        self._require_idle()
        if self._faulted or self.is_set():
            raise PermissionError("Operator unavailable while halted or faulted")
        fields={"history":{"obligation_id"},"list":{"limit"},
                "note":{"obligation_id","expected_head","kind","evidence_path"}}
        if type(action) is not str or action not in fields or set(inputs)!=fields[action]:
            raise ValueError("unsupported obligation action or inputs")
        from .deliverable_obligations import ObligationStore, NOTE_KINDS
        from .checklist_store import _hash
        _hash(plan_id)
        self._reserve_local_action(Action.DRAFT)
        try:
            path=self._directory/"operator-obligations.sqlite3"
            if action=="list" and not os.path.lexists(path):
                return ObligationStore.empty_list(plan_id,inputs["limit"])
            if not os.path.lexists(path):
                raise ValueError("obligation history unavailable")
            with ObligationStore(path,existing_only=True,read_only=action!="note") as store:
                kwargs=dict(now=self._clock(),halted=self.is_set(),halt_check=self.is_set)
                if action=="list":
                    return store.list_plan(plan_id,limit=inputs["limit"],**kwargs)
                record=store.history(plan_id,inputs["obligation_id"],**kwargs)
                if action=="history":
                    return record
                if confirmed is not True:
                    raise PermissionError("explicit historical evidence note confirmation required")
                _hash(inputs["expected_head"])
                if (inputs["expected_head"]!=record["head_sha256"] or
                        type(inputs["kind"]) is not str or inputs["kind"] not in NOTE_KINDS):
                    raise ValueError("obligation head or note kind mismatch")
                from .evidence import fingerprint
                reference=fingerprint(inputs["evidence_path"],halted=self.is_set(),halt_check=self.is_set)
                return store.note(plan_id,inputs["obligation_id"],kind=inputs["kind"],
                    expected_head=inputs["expected_head"],reference=reference,
                    now=self._clock(),confirmed=True,halted=self.is_set(),halt_check=self.is_set)
        finally:
            self._operator_active=False

    def simulated_invoice_action(self,action,plan_id,*,confirmed=None,**inputs):
        """Fixed local receivables simulation, never a real invoice or payment."""
        self._require_idle()
        if self._faulted or self.is_set():
            raise PermissionError("Operator unavailable while halted or faulted")
        fields={"preview":{"obligation_id","expected_obligation_head","issue_date"},
                "create":{"obligation_id","expected_obligation_head","issue_date","expected_invoice_id"},
                "history":{"invoice_id"},
                "find":set(),
                "lifecycle":{"obligation_id","expected_obligation_head","as_of"},
                "cashflow":{"invoice_id","expected_head","expected_obligation_head","as_of","reserve_bps"},
                "payment":{"invoice_id","expected_head","sim_reference","amount","paid_on"}}
        if type(action) is not str or action not in fields or set(inputs)!=fields[action]:
            raise ValueError("unsupported simulated invoice action or inputs")
        from .checklist_store import _hash
        from .simulated_receivables import InvoiceStore, build_invoice
        from .deliverable_obligations import ObligationStore
        from .scenario_store import ScenarioStore
        _hash(plan_id)
        if action in ("create","payment") and confirmed is not True:
            raise PermissionError("explicit local simulation confirmation required")
        self._reserve_local_action(Action.DRAFT)
        try:
            path=self._directory/"operator-simulated-invoices.sqlite3"
            obligations=self._directory/"operator-obligations.sqlite3"
            def opts():
                return dict(now=self._clock(),halted=self.is_set(),halt_check=self.is_set)
            def obligation(key):
                with ObligationStore(obligations,existing_only=True,read_only=True) as store:
                    return store.history(plan_id,key,**opts())
            if action in ("preview","create"):
                record=obligation(inputs["obligation_id"])
                if record["head_sha256"]!=_hash(inputs["expected_obligation_head"]):
                    raise ValueError("obligation changed; inspect current evidence")
                with ScenarioStore(self._directory/"scout-leads.sqlite3") as store:
                    saved=store.get(plan_id,halted=self.is_set())
                invoice=build_invoice(record,saved,issue_date=inputs["issue_date"],**opts())
                if action=="preview":
                    return invoice
                if invoice["invoice_id"]!=_hash(inputs["expected_invoice_id"]):
                    raise ValueError("invoice simulation preview changed")
                if obligation(record["obligation_id"])!=record:
                    raise ValueError("obligation changed before invoice creation")
                with InvoiceStore(path,existing_only=os.path.lexists(path)) as store:
                    return store.create(invoice,confirmed=True,**opts())
            if action=="lifecycle":
                from .operator_lifecycle import project_lifecycle
                def read_invoice():
                    if not os.path.lexists(path):
                        return None
                    with InvoiceStore(path,existing_only=True,read_only=True) as store:
                        return store.find(plan_id,**opts())
                current=obligation(inputs["obligation_id"])
                if current["head_sha256"]!=_hash(inputs["expected_obligation_head"]):
                    raise ValueError("obligation evidence changed; refresh")
                record=read_invoice()
                result=project_lifecycle(current,record,plan_id,
                    as_of=inputs["as_of"],halted=self.is_set())
                if (read_invoice()!=record or obligation(inputs["obligation_id"])!=current
                        or self.is_set()):
                    raise ValueError("lifecycle history changed; refresh")
                return result
            if action=="find" and not os.path.lexists(path):
                return None
            with InvoiceStore(path,existing_only=True,read_only=action!="payment") as store:
                if action=="find":
                    return store.find(plan_id,**opts())
                record=store.history(plan_id,inputs["invoice_id"],**opts())
                if action=="history":
                    return record
                invoice=record["invoice"]
                if action=="cashflow":
                    from .cashflow_projection import project_cashflow
                    if record["head_sha256"]!=_hash(inputs["expected_head"]):
                        raise ValueError("simulation receipt history changed; refresh")
                    current=obligation(invoice["obligation_id"])
                    if current["head_sha256"]!=_hash(inputs["expected_obligation_head"]):
                        raise ValueError("obligation evidence changed; reopen from refreshed history")
                    with ScenarioStore(self._directory/"scout-leads.sqlite3") as scenarios:
                        saved=scenarios.get(plan_id,halted=self.is_set())
                    result=project_cashflow(record,current,saved,as_of=inputs["as_of"],
                        reserve_bps=inputs["reserve_bps"],halted=self.is_set(),halt_check=self.is_set)
                    if (obligation(invoice["obligation_id"])!=current or
                            store.history(plan_id,inputs["invoice_id"],**opts())!=record or self.is_set()):
                        raise ValueError("modeled cash-flow scope changed; refresh")
                    return result
                if obligation(invoice["obligation_id"])["head_sha256"]!=invoice["obligation_head_sha256"]:
                    raise ValueError("obligation evidence changed; simulation held for review")
                return store.payment(plan_id,inputs["invoice_id"],
                    expected_head=inputs["expected_head"],sim_reference=inputs["sim_reference"],
                    amount=inputs["amount"],paid_on=inputs["paid_on"],confirmed=True,**opts())
        finally:
            self._operator_active=False

    def browser_fixture(self,fixture_id,*,confirmed=None):
        """Fixed, explicit local diagnostics; no caller URL, plan, clock or callback."""
        self._require_idle()
        if self._faulted or self.is_set():
            raise PermissionError("Scout diagnostics unavailable while halted or faulted")
        if confirmed is not True:
            raise PermissionError("explicit local fixture confirmation required")
        from .browser_contract import plan_fixture
        from .browser_fixture_runner import _run_fixture
        plan=plan_fixture(fixture_id,request_limit=2,timeout_ms=5000,halted=self.is_set())
        self._reserve_local_action(Action.SIMULATE)
        try:
            if self._council_pending():
                self.set()
                raise PermissionError("outstanding Council reservation requires halted recovery")
            result=_run_fixture(plan,halted=self.is_set(),halt_check=self.is_set)
            if self.is_set():
                raise PermissionError("Scout diagnostic result withheld after halt")
            return result
        except BaseException:
            if not self.is_set():
                try:
                    self.set()
                except BaseException:
                    self._stop.set()
                    self._faulted=True
            raise
        finally:
            self._browser_active=False

    def browser_process_pending(self):
        """Owner-thread state; remains true until the supervisor is collected."""
        self._require_owner()
        return self._browser_job is not None

    def _browser_process_fault(self):
        if not self.is_set():
            try:
                self.set()
            except BaseException:
                self._stop.set()
                self._faulted=True

    def start_browser_process(self,fixture_id,*,confirmed=None):
        """Reserve and launch one fixed offline diagnostic; never accept a Future or callback."""
        self._require_idle()
        if self._faulted or self.is_set():
            raise PermissionError("Scout diagnostics unavailable while halted or faulted")
        if confirmed is not True:
            raise PermissionError("explicit local fixture confirmation required")
        from .browser_contract import plan_fixture
        from .browser_process import _supervise, DEFAULT_PARENT_MS
        plan=plan_fixture(fixture_id,request_limit=2,timeout_ms=5000,halted=self.is_set())
        self._reserve_local_action(Action.SIMULATE)
        try:
            if self._council_pending():
                self.set()
                raise PermissionError("outstanding Council reservation requires halted recovery")
            self._browser_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix="scout-fixture")
            # The worker only receives the fixed plan and the thread-safe halt reader.
            # It cannot use the owner's SQLite connection or change runtime state.
            self._browser_job=self._browser_executor.submit(
                _supervise,plan,halt_check=self.is_set,timeout_ms=DEFAULT_PARENT_MS)
        except BaseException:
            try:
                if self._browser_executor is not None:
                    self._browser_executor.shutdown(wait=True,cancel_futures=True)
            finally:
                self._browser_executor=None
                self._browser_job=None
                self._browser_active=False
                self._browser_process_fault()
            raise

    def _collect_browser_process(self,*,wait):
        self._require_owner()
        job=self._browser_job
        if job is None:
            raise PermissionError("no reserved Scout diagnostic")
        if not wait and not job.done():
            return None
        try:
            report=job.result()
            if self.is_set():
                raise PermissionError("Scout diagnostic result withheld after halt")
            return report
        except BaseException as exc:
            from .browser_process import ProcessDenied
            self._browser_process_fault()
            if isinstance(exc,ProcessDenied) and exc.reason=="WORKER_CLEANUP_FAILED":
                self._faulted=True
            raise
        finally:
            # No idle/close/resume until supervisor thread has joined.
            self._browser_executor.shutdown(wait=True,cancel_futures=True)
            self._browser_executor=None
            self._browser_job=None
            self._browser_active=False

    def poll_browser_process(self):
        """Nonblocking owner collection; None means still reserved/running."""
        return self._collect_browser_process(wait=False)

    def drain_browser_process(self):
        """Shutdown-only collection; never release a result while halted."""
        self._require_owner()
        if not self.is_set():
            raise PermissionError("halt before draining Scout diagnostic")
        if self._browser_job is None:
            return
        try:
            self._collect_browser_process(wait=True)
        except Exception:
            # The halt remains asserted; no result or automatic replay.
            if self._browser_job is not None:
                raise

    def _read(self):
        rows=self.events.db.execute(
            """SELECT CASE WHEN typeof(slot)='integer' AND slot=1 THEN 1 END,
            CASE WHEN typeof(state)='text' AND length(CAST(state AS BLOB)) BETWEEN 1 AND 13
                 THEN CAST(state AS BLOB) END,
            CASE WHEN typeof(reason)='text' AND length(CAST(reason AS BLOB)) BETWEEN 1 AND 15
                 THEN CAST(reason AS BLOB) END,
            CASE WHEN typeof(revision)='integer' THEN revision END,
            CASE WHEN typeof(changed_at)='text' AND length(CAST(changed_at AS BLOB))=32
                 THEN CAST(changed_at AS BLOB) END
            FROM main.runtime_guard_v1 LIMIT 2""").fetchall()
        if not rows:
            return None
        if len(rows)!=1:
            raise ValueError("invalid runtime state cardinality")
        slot,state,reason,revision,stamp=rows[0]
        if any(type(value) is not bytes for value in (state,reason,stamp)):
            raise ValueError("invalid persisted runtime state")
        try:
            state,reason,stamp=(value.decode("ascii") for value in (state,reason,stamp))
        except UnicodeDecodeError:
            raise ValueError("invalid persisted runtime state") from None
        if (slot!=1 or type(state) is not str or state not in _REASONS
                or type(reason) is not str or reason not in _REASONS[state]
                or type(revision) is not int or not 1<=revision<=MAX_REVISION
                or type(stamp) is not str
                or _timestamp(stamp).isoformat(timespec="microseconds")!=stamp):
            raise ValueError("invalid persisted runtime state")
        return dict(state=state,reason=reason,revision=revision,changed_at=stamp)

    def status(self):
        if self._closed:
            raise PermissionError("runtime closed")
        try:
            previous=self._read()
            if previous is None:
                raise ValueError("runtime state missing")
            if not self.is_set() and previous["state"]!="offline_ready":
                raise ValueError("persisted runtime state disagrees with active session")
        except BaseException:
            # A failed status read must not leave an engaged runtime active.
            self._stop.set()
            self._faulted=True
            self._advisory_preview=None
            self._owner_review=None
            self._sam_consent=None
            raise
        return dict(previous,persisted_state=previous["state"],
            state="halted" if self.is_set() else previous["state"],
            reason="persistence_fault" if self._faulted else previous["reason"],
            council_recovered_count=self.council_recovered_count,
            council_escalated_count=self.council_escalated_count,
            advisory_recovered_count=self.advisory_recovered_count,
            advisory_escalated_count=self.advisory_escalated_count,
            advisory_cleanup_unconfirmed=self._live_advisory_marker_pending(),external_authority=False)

    def _persist(self,state,reason):
        now=self._clock()
        if type(now) is not datetime or now.utcoffset() is None:
            raise ValueError("aware runtime clock required")
        stamp=now.astimezone(timezone.utc).isoformat(timespec="microseconds")
        db=self.events.db
        db.execute("BEGIN IMMEDIATE")
        try:
            old=self._read()
            if old is None and reason!="startup":
                raise ValueError("runtime state missing")
            if old is not None and _timestamp(old["changed_at"])>_timestamp(stamp):
                raise ValueError("runtime clock moved backward")
            revision=1 if old is None else old["revision"]+1
            if revision>MAX_REVISION:
                raise ValueError("runtime revision limit reached")
            result=db.execute("""INSERT INTO main.runtime_guard_v1 VALUES (1,?,?,?,?)
                ON CONFLICT(slot) DO UPDATE SET state=excluded.state,reason=excluded.reason,
                revision=excluded.revision,changed_at=excluded.changed_at""",
                (state,reason,revision,stamp))
            expected=dict(state=state,reason=reason,revision=revision,changed_at=stamp)
            if result.rowcount!=1 or self._read()!=expected:
                raise ValueError("runtime state not persisted")
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise

    def set(self):
        # Cooperative cancellation must precede disk operations.
        with self._halt_lock:
            self._halt_generation += 1
            self._stop.set()
        self._require_owner()
        self._advisory_preview=None
        try:
            self._persist("halted","emergency")
        except BaseException:
            self._faulted=True
            raise

    def _require_sam_resume_clear(self):
        """Read-only interlock; no ledger creation, recovery or dispatch."""
        from .sam_accounting_oversight import permits_offline_resume
        try:
            if permits_offline_resume(self.sam_accounting_status()) is True:
                return
        except Exception:
            # Do not expose protected accounting diagnostics to the desktop.
            pass
        if not self.is_set():
            self.set()
        raise PermissionError("SAM accounting requires halted review") from None

    def _finish_resume(self, generation, *, clear):
        # Never hold the signal lock while persisting or invoking callbacks.
        with self._halt_lock:
            if self._faulted:
                self._stop.set()
                raise PermissionError("runtime unavailable; restart and recover")
            interrupted = self._halt_generation != generation or (not clear and self.is_set())
            if not interrupted:
                if clear:
                    self._stop.clear()
                return
        # Only the owner persists the interruption. The event remains set.
        self.set()
        raise PermissionError("emergency halt interrupted resume")

    def resume(self):
        with self._halt_lock:
            generation = self._halt_generation
        self._require_idle()
        if self._faulted:
            raise PermissionError("runtime unavailable; restart and recover")
        if not self._stop.is_set():
            # An idempotent resume must still validate durable admission state.
            self.status()
            self._require_sam_resume_clear()
            self._finish_resume(generation, clear=False)
            return
        try:
            if self._council_pending():
                raise PermissionError("unfinished Council reservations require halted recovery")
            if self._live_advisory_marker_pending():
                raise PermissionError("advisory process cleanup unconfirmed; quarantine retained")
            if self._advisory_pending():
                raise PermissionError("unfinished advisory reservations require halted recovery")
            self._require_sam_resume_clear()
            self._persist("offline_ready","explicit_resume")
        except PermissionError:
            raise
        except BaseException:
            self._faulted=True
            raise
        self._finish_resume(generation, clear=True)

    def close(self):
        if self._closed:
            return
        self._require_owner()
        if self._council_active or self._operator_active or self._browser_active or self._advisory_active:
            raise PermissionError("Local Council, Operator, Scout or advisory action must drain before close")
        self._stop.set()
        try:
            self._persist("halted","shutdown")
        finally:
            self._closed=True
            try:
                self.events.close()
            finally:
                self._lock.close()
