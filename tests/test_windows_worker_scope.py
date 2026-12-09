import unittest
from threading import Thread
from unittest.mock import Mock, patch

from nexus_exchange import windows_worker_scope as scope


class AdmittedWorkerScopeTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.ticket = dict(plan_id='a'*64, reservation_id='b'*64,
                           request_sha256='c'*64, attempt=1)
        self.worker = dict(job=object(), process_handle=1, thread_handle=2,
            contains=Mock(), resume=Mock(), exited=Mock(), timeout_ms=1000,
            write_chunk=Mock(), close_writer=Mock())
        self.runner = Mock()
        self.runner.run.side_effect = lambda **kw: self.events.append('run') or 'EXIT_OBSERVED'
        self.runner._require_drained.side_effect = lambda: self.events.append('drain')
        self.create = Mock(side_effect=lambda: self.events.append('create') or self.worker)
        self.cleanup = Mock(side_effect=lambda: self.events.append('cleanup') or True)
        self.halt = Mock(return_value=False)
        self.db, self.store = object(), object()
        self.addCleanup(patch.stopall)
        self.bridge = patch.object(scope, '_create_admitted_staged_worker').start()
        self.bridge.side_effect = self.admit
        self.bind = patch.object(scope, '_bind_admitted_staged_member').start()
        self.bind.side_effect = lambda **kw: (self.events.append('bind') or self.runner, object())
        self.owner = scope._AdmittedWorkerScope(create_suspended=self.create,
                                               cleanup_owned=self.cleanup)

    def admit(self, *args, **kw):
        self.events.append('admit')
        kw['create_suspended']()
        self.events.append('recheck')

    def run_owner(self, **changes):
        params = dict(marker_db=self.db, store=self.store, ticket=self.ticket,
            frame=b'frame', expected_body_sha256='d'*64, halt_check=self.halt,
            approved=True)
        return self.owner.run(**dict(params, **changes))

    def test_one_ordered_scope_and_exact_binding(self):
        original = dict(self.ticket)
        def create():
            self.events.append('create')
            self.ticket['attempt'] = 3
            return self.worker
        self.create.side_effect = create
        self.assertEqual(self.run_owner(), 'EXIT_OBSERVED')
        self.assertEqual(self.events, ['admit', 'create', 'recheck', 'bind', 'run', 'drain', 'cleanup'])
        self.assertEqual(self.bind.call_args.kwargs['ticket'], original)
        self.assertIs(self.bind.call_args.kwargs['halt_check'], self.halt)
        self.assertIs(self.bind.call_args.kwargs['job'], self.worker['job'])
        with self.assertRaises(scope.WorkerRunDenied):
            self.run_owner()
        self.cleanup.assert_called_once_with()

    def test_creation_exception_still_cleans(self):
        self.create.side_effect = OSError('partial creation')
        with self.assertRaises(OSError):
            self.run_owner()
        self.bind.assert_not_called()
        self.cleanup.assert_called_once_with()

    def test_postcreation_admission_failure_still_cleans(self):
        def fail(*args, **kw):
            kw['create_suspended']()
            raise PermissionError('drift')
        self.bridge.side_effect = fail
        with self.assertRaises(PermissionError):
            self.run_owner()
        self.bind.assert_not_called()
        self.cleanup.assert_called_once_with()

    def test_binding_failure_still_cleans(self):
        self.bind.side_effect = ValueError('invalid binding')
        with self.assertRaises(ValueError):
            self.run_owner()
        self.runner.run.assert_not_called()
        self.cleanup.assert_called_once_with()

    def test_drain_failure_never_returns_success(self):
        self.runner._require_drained.side_effect = scope.WorkerRunDenied('drain')
        with self.assertRaises(scope.WorkerRunDenied):
            self.run_owner()
        self.cleanup.assert_called_once_with()

    def test_cleanup_unknown_supersedes_success(self):
        self.cleanup.side_effect = None
        self.cleanup.return_value = None
        with self.assertRaisesRegex(scope.WorkerRunDenied, 'CLEANUP_UNCONFIRMED'):
            self.run_owner()
        self.runner._require_drained.assert_called_once_with()

    def test_cleanup_on_interrupt(self):
        self.runner.run.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.run_owner()
        self.cleanup.assert_called_once_with()

    def test_foreign_thread_cannot_consume_or_clean(self):
        errors = []
        def foreign():
            try:
                self.run_owner()
            except Exception as exc:
                errors.append(exc)
        thread = Thread(target=foreign)
        thread.start()
        thread.join()
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], scope.WorkerRunDenied)
        self.cleanup.assert_not_called()
        self.assertEqual(self.run_owner(), 'EXIT_OBSERVED')

    def test_reentrant_scope_denied(self):
        def create():
            with self.assertRaises(scope.WorkerRunDenied):
                self.run_owner()
            return self.worker
        self.create.side_effect = create
        self.assertEqual(self.run_owner(), 'EXIT_OBSERVED')
        self.bridge.assert_called_once()
        self.cleanup.assert_called_once_with()

    def test_unknown_consent_cleans_without_admission(self):
        with self.assertRaises(scope.WorkerRunDenied):
            self.run_owner(approved=1)
        self.bridge.assert_not_called()
        self.cleanup.assert_called_once_with()

    def test_unexpected_creation_fields_rejected(self):
        self.worker['approved'] = True
        with self.assertRaisesRegex(scope.WorkerRunDenied, 'CREATION_INVALID'):
            self.run_owner()
        self.bind.assert_not_called()
        self.cleanup.assert_called_once_with()
