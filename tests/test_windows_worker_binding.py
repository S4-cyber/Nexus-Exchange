"""Real lifecycle policy, synthetic OS operations; no process is launched."""
import unittest
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import Mock

from nexus_exchange import advisory_launch_marker as marker
from nexus_exchange.advisory_attempts import AdvisoryAttemptStore
from nexus_exchange.windows_worker_reservation import (
    _bind_reserved_member, _bind_reserved_member_with_recovery)
from test_context_packet import snapshot, NOW, PLAN
from test_local_advisory_integration import MODEL

from nexus_exchange.windows_worker_cancel import _CancellationLatch
from nexus_exchange.windows_worker_job import _Job, JobDenied
from nexus_exchange.windows_worker_run import _BoundWorkerRun, WorkerRunDenied


class WorkerBindingTests(unittest.TestCase):
    def setUp(self):
        self.members = 1
        self.api = Mock()
        self.api.active.side_effect = lambda _: self.members
        self.api.terminate.side_effect = lambda _: self.finish()
        self.job = _Job(self.api, 10)
        self.contains = Mock(side_effect=lambda j, p: j == 10 and p == 20 and self.members == 1)
        self.job.adopt_created_member(20, contains=self.contains)
        self.latch = _CancellationLatch(lambda: False)
        self.resume = Mock(side_effect=lambda _: self.finish() or 1)
        self.exited = Mock(side_effect=lambda p: p == 20 and self.members == 0)
        self.addCleanup(self.job.close)

    def finish(self):
        self.members = 0

    def bind(self, **changes):
        opts = dict(job=self.job, process_handle=20, thread_handle=30,
                    contains=self.contains, resume=self.resume, exited=self.exited,
                    latch=self.latch, timeout_ms=1000, drain_ms=1000)
        return _BoundWorkerRun.bind_created_member(**dict(opts, **changes))

    def test_exact_member_is_used_for_resume_and_exit(self):
        runner = self.bind()
        self.assertEqual(runner.run(approved=True), 'EXIT_OBSERVED')
        self.resume.assert_called_once_with(30)
        self.assertEqual([c.args for c in self.exited.call_args_list], [(20,)] * 4)
        self.api.terminate.assert_called_once_with(10)
        with self.assertRaises(JobDenied):
            self.bind()
        with self.assertRaises(WorkerRunDenied):
            runner.run(approved=True)

    def test_same_latch_cancels_before_resume_and_drains_exact_member(self):
        runner = self.bind()
        self.latch.request()
        self.assertEqual(runner.run(approved=True), 'CANCELLED')
        self.resume.assert_not_called()
        self.assertEqual([c.args for c in self.exited.call_args_list], [(20,)] * 3)
        self.assertEqual(self.job.active(), 0)

    def test_zero_count_before_child_signal_still_drains(self):
        runner = self.bind()
        self.latch.request()
        self.exited.side_effect = [False, True, True, True]
        self.assertEqual(runner.run(approved=True), 'CANCELLED')
        self.resume.assert_not_called()
        self.assertEqual([c.args for c in self.exited.call_args_list], [(20,)] * 4)
        self.assertEqual(self.job.active(), 0)

    def test_wrong_handle_does_not_consume_valid_binding(self):
        with self.assertRaises(JobDenied):
            self.bind(process_handle=21)
        self.assertEqual(self.bind().run(approved=True), 'EXIT_OBSERVED')

    def test_invalid_configuration_does_not_consume_valid_binding(self):
        for changes in (dict(timeout_ms=True), dict(drain_ms=0), dict(thread_handle=20),
                        dict(thread_handle=False), dict(exited=None), dict(latch=object())):
            with self.subTest(changes=changes), self.assertRaises((ValueError, TypeError)):
                self.bind(**changes)
        self.assertEqual(self.bind().run(approved=True), 'EXIT_OBSERVED')

    def test_foreign_latch_owner_denied_before_binding(self):
        latches = []
        thread = Thread(target=lambda: latches.append(_CancellationLatch(lambda: False)))
        thread.start()
        thread.join()
        with self.assertRaises(WorkerRunDenied):
            self.bind(latch=latches[0])
        self.assertEqual(self.bind().run(approved=True), 'EXIT_OBSERVED')

    def reserved_binding(self, *, change=None, recovery_halt=None):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        db = sqlite3.connect(Path(root.name) / 'events.sqlite3', isolation_level=None)
        self.addCleanup(db.close)
        marker.initialize(db)
        store = AdvisoryAttemptStore(Path(root.name) / 'ledger.sqlite3')
        self.addCleanup(store.db.close)
        reserved = store.reserve(snapshot(), MODEL, now=NOW, approved=True, halted=False)
        ticket = reserved['ticket']
        marker.arm(db, ticket['reservation_id'])
        supplied = dict(ticket, **(change or {}))
        factory = (_bind_reserved_member if recovery_halt is None
                   else _bind_reserved_member_with_recovery)
        bound = factory(
            marker_db=db, store=store, ticket=supplied,
            halt_check=(lambda: False) if recovery_halt is None else recovery_halt,
            job=self.job, process_handle=20, thread_handle=30,
            contains=self.contains, resume=self.resume, exited=self.exited,
            timeout_ms=1000, drain_ms=1000)
        return db, store, ticket, supplied, *bound

    def test_reserved_binding_preserves_durable_records_and_pins_ticket(self):
        db, store, ticket, supplied, runner, latch = self.reserved_binding()
        before = (db.total_changes, store.db.total_changes)
        supplied['reservation_id'] = 'f' * 64
        self.assertEqual(runner.run(approved=True), 'EXIT_OBSERVED')
        self.assertEqual((db.total_changes, store.db.total_changes), before)
        marker.require_armed(db, ticket['reservation_id'])
        self.assertEqual(store.status(PLAN, halted=False)['state'], 'RESERVED')
        self.assertFalse(latch.halted())
        self.resume.assert_called_once_with(30)

    def test_reserved_binding_rejects_wrong_request_pin(self):
        db, store, ticket, _, runner, latch = self.reserved_binding(
            change={'request_sha256': 'f' * 64})
        self.assertEqual(runner.run(approved=True), 'CANCELLED')
        self.assertTrue(latch.halted())
        self.resume.assert_not_called()
        marker.require_armed(db, ticket['reservation_id'])
        self.assertEqual(store.status(PLAN, halted=False)['state'], 'RESERVED')
        self.assertEqual(self.job.active(), 0)

    def test_reserved_binding_rejects_replaced_marker(self):
        db, store, ticket, _, runner, latch = self.reserved_binding()
        marker.clear(db, ticket['reservation_id'])
        marker.arm(db, 'f' * 64)
        self.assertEqual(runner.run(approved=True), 'CANCELLED')
        self.resume.assert_not_called()
        marker.require_armed(db, 'f' * 64)
        self.assertTrue(latch.halted())
        self.assertEqual(self.job.active(), 0)

    def test_reserved_binding_rejects_terminal_ledger(self):
        db, store, ticket, _, runner, latch = self.reserved_binding()
        store.recover_interrupted(PLAN, now=NOW, halted=True,
                                  exclusive_owner=True, worker_drained=True)
        self.assertEqual(runner.run(approved=True), 'CANCELLED')
        self.resume.assert_not_called()
        self.assertTrue(latch.halted())
        marker.require_armed(db, ticket['reservation_id'])
        self.assertEqual(store.status(PLAN, halted=False)['state'], 'INTERRUPTED')

    def test_marker_loss_during_resume_denies_and_drains(self):
        db, store, ticket, _, runner, latch = self.reserved_binding()

        def resume(_):
            marker.clear(db, ticket['reservation_id'])
            self.finish()
            return 1

        self.resume.side_effect = resume
        with self.assertRaises(WorkerRunDenied):
            runner.run(approved=True)
        self.assertTrue(latch.halted())
        self.assertEqual(self.job.active(), 0)
        self.assertFalse(marker.live_pending(db))
        self.assertEqual(store.status(PLAN, halted=False)['state'], 'RESERVED')

    def test_halted_recovery_inspects_exact_drained_reservation_without_writes(self):
        halt = Mock(return_value=False)
        db, store, ticket, supplied, runner, latch, inspect = self.reserved_binding(
            recovery_halt=halt)
        self.assertEqual(runner.run(approved=True), 'EXIT_OBSERVED')
        with self.assertRaises(PermissionError):
            inspect()
        halt.return_value = True
        supplied['request_sha256'] = 'f' * 64
        before = db.total_changes, store.db.total_changes
        report = inspect()
        self.assertEqual(report, dict(state='RESERVED', attempt=1, historical_only=True,
            independently_verified=False, execution_eligible=False,
            external_authority=False, dispatch_enabled=False))
        self.assertEqual((db.total_changes, store.db.total_changes), before)
        marker.require_armed(db, ticket['reservation_id'])
        self.assertEqual(store.inspect_recovery_ticket(ticket, halted=True)['state'], 'RESERVED')
        self.job.close()
        with self.assertRaises(PermissionError):
            inspect()

    def test_halted_recovery_denies_marker_loss(self):
        halt = Mock(return_value=False)
        db, store, ticket, supplied, runner, latch, inspect = self.reserved_binding(
            recovery_halt=halt)
        self.assertEqual(runner.run(approved=True), 'EXIT_OBSERVED')
        halt.return_value = True
        marker.clear(db, ticket['reservation_id'])
        before = db.total_changes, store.db.total_changes
        with self.assertRaises(PermissionError):
            inspect()
        self.assertEqual((db.total_changes, store.db.total_changes), before)
        self.assertEqual(store.inspect_recovery_ticket(ticket, halted=True)['state'], 'RESERVED')

    def claimed_binding(self, *, recovery_halt=None, staged_writer=None, admitted=False):
        from datetime import timedelta
        from nexus_exchange.ollama_armed import initialize_dispatch_claims, claim_armed_generate
        from nexus_exchange.windows_worker_reservation import (
            _bind_claimed_member, _bind_claimed_member_with_recovery, _bind_staged_claimed_member)
        from test_advisory_current_scope_integration import refresh

        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        db = sqlite3.connect(Path(root.name) / 'events.sqlite3', isolation_level=None)
        self.addCleanup(db.close)
        marker.initialize(db)
        initialize_dispatch_claims(db)
        if admitted:
            from nexus_exchange.ollama_worker_admission import initialize_worker_bindings
            initialize_worker_bindings(db)
        store = AdvisoryAttemptStore(Path(root.name) / 'ledger.sqlite3')
        self.addCleanup(store.db.close)
        original = snapshot(held=True, reference=True)
        current = refresh(original)
        reserved = store.reserve(original, MODEL, now=NOW, approved=True, halted=False)
        ticket = reserved['ticket']
        marker.arm(db, ticket['reservation_id'])
        if staged_writer is None:
            _, raw = claim_armed_generate(db, store, ticket, original, current, 'qwen3:14b', MODEL,
                now=NOW+timedelta(microseconds=100), approved=True, halted=False)
            factory = (_bind_claimed_member if recovery_halt is None
                       else _bind_claimed_member_with_recovery)
            payload = dict(prepared_body=raw)
        else:
            from nexus_exchange.ollama_staging import claim_and_stage_generate, open_staged_generate
            frame, pin = claim_and_stage_generate(db, store, ticket, original, current,
                'qwen3:14b', MODEL, now=NOW+timedelta(microseconds=100),
                approved=True, halt_check=lambda: False)
            raw = open_staged_generate(frame, ticket, pin)
            factory = _bind_staged_claimed_member
            payload = dict(frame=frame, expected_body_sha256=pin,
                write_chunk=staged_writer[0], close_writer=staged_writer[1])
            if admitted:
                from nexus_exchange.ollama_staged_admission import consume_staged_worker_admission
                from nexus_exchange.windows_worker_admitted import _bind_admitted_staged_member
                consume_staged_worker_admission(db, store, ticket, frame, pin,
                    approved=True, halt_check=lambda: False)
                factory = _bind_admitted_staged_member
                payload['approved'] = True
        bound = factory(marker_db=db, store=store, ticket=ticket,
            halt_check=(lambda: False) if recovery_halt is None else recovery_halt,
            **payload, job=self.job,
            process_handle=20, thread_handle=30, contains=self.contains, resume=self.resume,
            exited=self.exited, timeout_ms=5000 if admitted else 1000, drain_ms=1000)
        return db, store, ticket, raw, *bound

    def test_claimed_binding_preserves_real_ledger_and_receipt(self):
        from hashlib import sha256
        from nexus_exchange.ollama_armed import inspect_armed_dispatch

        db, store, ticket, raw, runner, latch = self.claimed_binding()
        before = db.total_changes, store.db.total_changes
        self.assertEqual(runner.run(approved=True), 'EXIT_OBSERVED')
        self.resume.assert_called_once_with(30)
        self.assertFalse(latch.halted())
        self.assertEqual((db.total_changes, store.db.total_changes), before)
        self.assertEqual(inspect_armed_dispatch(db, ticket)['body_sha256'], sha256(raw).hexdigest())
        store.require_reserved_ticket(ticket)

    def test_claimed_binding_missing_receipt_cancels_and_drains(self):
        db, store, ticket, _, runner, latch = self.claimed_binding()
        db.execute('DELETE FROM main.advisory_dispatch_v1')
        self.assertEqual(runner.run(approved=True), 'CANCELLED')
        self.resume.assert_not_called()
        self.assertTrue(latch.halted())
        self.assertEqual(self.job.active(), 0)
        marker.require_armed(db, ticket['reservation_id'])
        store.require_reserved_ticket(ticket)

    def test_claimed_binding_receipt_drift_during_resume_denies_and_drains(self):
        db, store, ticket, _, runner, latch = self.claimed_binding()

        def resume(_):
            db.execute('UPDATE main.advisory_dispatch_v1 SET body_sha256=?', ('f'*64,))
            self.finish()
            return 1

        self.resume.side_effect = resume
        with self.assertRaises(WorkerRunDenied):
            runner.run(approved=True)
        self.assertTrue(latch.halted())
        self.assertEqual(self.job.active(), 0)
        marker.require_armed(db, ticket['reservation_id'])
        store.require_reserved_ticket(ticket)

    def test_claimed_recovery_read_only_with_real_ledger(self):
        from hashlib import sha256

        halt = Mock(return_value=False)
        db, store, ticket, raw, runner, latch, inspect = self.claimed_binding(recovery_halt=halt)
        self.assertEqual(runner.run(approved=True), 'EXIT_OBSERVED')
        halt.return_value = True
        before = db.total_changes, store.db.total_changes
        result = inspect()
        self.assertEqual(result['claim_state'], 'CLAIM_RECORDED')
        self.assertEqual(result['body_sha256'], sha256(raw).hexdigest())
        self.assertEqual(result['ledger_state'], 'RESERVED')
        self.assertTrue(result['requires_reconciliation'])
        for flag in ('dispatch_permitted', 'worker_drained', 'clear_permitted',
                     'retry_permitted', 'external_authority'):
            self.assertIs(result[flag], False)
        self.assertEqual((db.total_changes, store.db.total_changes), before)
        marker.require_armed(db, ticket['reservation_id'])
        store.require_reserved_ticket(ticket)

    def test_claimed_recovery_rejects_changed_receipt_after_drain(self):
        halt = Mock(return_value=False)
        db, store, ticket, raw, runner, latch, inspect = self.claimed_binding(recovery_halt=halt)
        self.assertEqual(runner.run(approved=True), 'EXIT_OBSERVED')
        halt.return_value = True
        db.execute('UPDATE main.advisory_dispatch_v1 SET body_sha256=?', ('f'*64,))
        before = db.total_changes, store.db.total_changes
        with self.assertRaises(PermissionError):
            inspect()
        self.assertEqual((db.total_changes, store.db.total_changes), before)
        marker.require_armed(db, ticket['reservation_id'])
        store.require_reserved_ticket(ticket)

    def test_staged_claimed_binding_sends_exact_frame_and_preserves_records(self):
        from hashlib import sha256
        from nexus_exchange.ollama_staging import open_staged_generate
        from nexus_exchange.ollama_armed import inspect_armed_dispatch

        sent = bytearray()
        write = Mock(side_effect=lambda chunk: sent.extend(chunk) or len(chunk))
        close = Mock(side_effect=self.finish)
        self.resume.side_effect = lambda _: 1
        db, store, ticket, raw, runner, latch = self.claimed_binding(staged_writer=(write, close))
        before = db.total_changes, store.db.total_changes
        self.assertEqual(runner.run(approved=True), 'EXIT_OBSERVED')
        close.assert_called_once()
        self.resume.assert_called_once_with(30)
        self.assertEqual(open_staged_generate(bytes(sent), ticket, sha256(raw).hexdigest()), raw)
        self.assertEqual((db.total_changes, store.db.total_changes), before)
        self.assertEqual(inspect_armed_dispatch(db, ticket)['body_sha256'], sha256(raw).hexdigest())
        store.require_reserved_ticket(ticket)

    def test_staged_claimed_binding_receipt_drift_during_write_drains_without_eof(self):
        write = Mock()
        close = Mock(side_effect=self.finish)
        self.resume.side_effect = lambda _: 1
        db, store, ticket, _, runner, latch = self.claimed_binding(staged_writer=(write, close))

        def changed(chunk):
            db.execute('UPDATE main.advisory_dispatch_v1 SET body_sha256=?', ('f'*64,))
            return len(chunk)

        write.side_effect = changed
        with self.assertRaises(WorkerRunDenied):
            runner.run(approved=True)
        write.assert_called_once()
        close.assert_not_called()
        self.assertTrue(latch.halted())
        self.assertEqual(self.job.active(), 0)
        marker.require_armed(db, ticket['reservation_id'])
        store.require_reserved_ticket(ticket)

    def test_admitted_staged_member_transfers_exact_frame_without_mutation(self):
        from hashlib import sha256
        from nexus_exchange.ollama_staging import open_staged_generate
        from nexus_exchange.ollama_binding_recovery import require_active_worker_binding

        sent = bytearray()
        write = Mock(side_effect=lambda chunk: sent.extend(chunk) or len(chunk))
        close = Mock(side_effect=self.finish)
        self.resume.side_effect = lambda _: 1
        db, store, ticket, raw, runner, latch = self.claimed_binding(
            staged_writer=(write, close), admitted=True)
        before = db.total_changes, store.db.total_changes
        self.assertEqual(runner.run(approved=True), 'EXIT_OBSERVED')
        close.assert_called_once()
        self.resume.assert_called_once_with(30)
        pin = sha256(raw).hexdigest()
        self.assertEqual(open_staged_generate(bytes(sent), ticket, pin), raw)
        require_active_worker_binding(db, ticket, pin)
        store.require_reserved_ticket(ticket)
        self.assertEqual((db.total_changes, store.db.total_changes), before)
        self.assertFalse(latch.halted())

    def test_admitted_staged_member_missing_binding_cancels_before_resume(self):
        write, close = Mock(), Mock(side_effect=self.finish)
        db, store, ticket, _, runner, latch = self.claimed_binding(
            staged_writer=(write, close), admitted=True)
        db.execute('DELETE FROM main.advisory_worker_binding_v1')
        self.assertEqual(runner.run(approved=True), 'CANCELLED')
        self.resume.assert_not_called()
        write.assert_not_called()
        close.assert_not_called()
        self.assertTrue(latch.halted())
        self.assertEqual(self.job.active(), 0)
        marker.require_armed(db, ticket['reservation_id'])
        store.require_reserved_ticket(ticket)

    def test_admitted_staged_member_binding_drift_during_write_denies_eof(self):
        write, close = Mock(), Mock(side_effect=self.finish)
        self.resume.side_effect = lambda _: 1
        db, store, ticket, _, runner, latch = self.claimed_binding(
            staged_writer=(write, close), admitted=True)

        def changed(chunk):
            db.execute('UPDATE main.advisory_worker_binding_v1 SET body_sha256=?', ('f'*64,))
            return len(chunk)

        write.side_effect = changed
        with self.assertRaises(WorkerRunDenied):
            runner.run(approved=True)
        write.assert_called_once()
        close.assert_not_called()
        self.assertTrue(latch.halted())
        self.assertEqual(self.job.active(), 0)
        marker.require_armed(db, ticket['reservation_id'])
        store.require_reserved_ticket(ticket)
