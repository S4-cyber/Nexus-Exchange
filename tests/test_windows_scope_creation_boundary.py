import unittest
from threading import Thread
from unittest.mock import Mock, patch
from nexus_exchange import windows_worker_scope as scope


class CreationBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.create = Mock(return_value=dict(job=object(), process_handle=1,
            thread_handle=2, contains=Mock(), resume=Mock(), exited=Mock(),
            timeout_ms=1000, write_chunk=Mock(), close_writer=Mock()))
        self.cleanup = Mock(return_value=True)
        self.owner = scope._AdmittedWorkerScope(create_suspended=self.create,
                                               cleanup_owned=self.cleanup)
        self.runner = Mock()
        self.runner.run.return_value = 'EXIT_OBSERVED'
        self.bridge = patch.object(scope, '_create_admitted_staged_worker').start()
        self.bind = patch.object(scope, '_bind_admitted_staged_member',
                                 return_value=(self.runner, object())).start()
        self.addCleanup(patch.stopall)

    def invoke(self):
        return self.owner.run(marker_db=object(), store=object(), ticket={},
            frame=b'fixture', expected_body_sha256='a'*64,
            halt_check=lambda: False, approved=True)

    def test_duplicate_creation_callback_denied(self):
        def bridge(*args, **kw):
            kw['create_suspended']()
            kw['create_suspended']()
        self.bridge.side_effect = bridge
        with self.assertRaises(scope.WorkerRunDenied):
            self.invoke()
        self.create.assert_called_once_with()
        self.bind.assert_not_called()
        self.cleanup.assert_called_once_with()

    def test_creation_callback_cannot_escape_bridge(self):
        callbacks = []
        def bridge(*args, **kw):
            callbacks.append(kw['create_suspended'])
            callbacks[0]()
        self.bridge.side_effect = bridge
        def late_bind(**kw):
            callbacks[0]()
        self.bind.side_effect = late_bind
        with self.assertRaises(scope.WorkerRunDenied):
            self.invoke()
        self.create.assert_called_once_with()
        self.cleanup.assert_called_once_with()
        with self.assertRaises(scope.WorkerRunDenied):
            callbacks[0]()

    def test_foreign_callback_denied_without_creation(self):
        errors = []
        def bridge(*args, **kw):
            def foreign():
                try:
                    kw['create_suspended']()
                except Exception as exc:
                    errors.append(exc)
            t = Thread(target=foreign)
            t.start()
            t.join()
            self.assertEqual(len(errors), 1)
            self.assertIsInstance(errors[0], scope.WorkerRunDenied)
            kw['create_suspended']()
        self.bridge.side_effect = bridge
        self.assertEqual(self.invoke(), 'EXIT_OBSERVED')
        self.create.assert_called_once_with()
        self.cleanup.assert_called_once_with()

    def test_missing_creation_denied(self):
        with self.assertRaises(scope.WorkerRunDenied):
            self.invoke()
        self.bind.assert_not_called()
        self.cleanup.assert_called_once_with()

    def test_failed_creation_cannot_be_retried_inside_bridge(self):
        self.create.side_effect = OSError('partial')
        def bridge(*args, **kw):
            with self.assertRaises(OSError):
                kw['create_suspended']()
            kw['create_suspended']()
        self.bridge.side_effect = bridge
        with self.assertRaises(scope.WorkerRunDenied):
            self.invoke()
        self.create.assert_called_once_with()
        self.bind.assert_not_called()
        self.cleanup.assert_called_once_with()
