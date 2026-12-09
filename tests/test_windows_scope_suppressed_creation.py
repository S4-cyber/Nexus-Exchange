import unittest
from unittest.mock import Mock, patch
from nexus_exchange import windows_worker_scope as scope


class SuppressedCreationTests(unittest.TestCase):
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

    def test_suppressed_duplicate_inside_bridge_blocks_binding(self):
        def bridge(*args, **kw):
            kw['create_suspended']()
            with self.assertRaises(scope.WorkerRunDenied):
                kw['create_suspended']()
        self.bridge.side_effect = bridge
        with self.assertRaises(scope.WorkerRunDenied):
            self.invoke()
        self.create.assert_called_once_with()
        self.bind.assert_not_called()
        self.runner.run.assert_not_called()
        self.cleanup.assert_called_once_with()

    def test_suppressed_late_callback_inside_bind_blocks_activation(self):
        callbacks = []
        def bridge(*args, **kw):
            callbacks.append(kw['create_suspended'])
            callbacks[0]()
        self.bridge.side_effect = bridge
        def bind(**kw):
            with self.assertRaises(scope.WorkerRunDenied):
                callbacks[0]()
            return self.runner, object()
        self.bind.side_effect = bind
        with self.assertRaises(scope.WorkerRunDenied):
            self.invoke()
        self.create.assert_called_once_with()
        self.runner.run.assert_not_called()
        self.cleanup.assert_called_once_with()

    def test_suppressed_late_callback_during_run_denies_result(self):
        callbacks = []
        def bridge(*args, **kw):
            callbacks.append(kw['create_suspended'])
            callbacks[0]()
        self.bridge.side_effect = bridge
        def run(**kw):
            with self.assertRaises(scope.WorkerRunDenied):
                callbacks[0]()
            return 'EXIT_OBSERVED'
        self.runner.run.side_effect = run
        with self.assertRaises(scope.WorkerRunDenied):
            self.invoke()
        self.create.assert_called_once_with()
        self.cleanup.assert_called_once_with()

    def test_suppressed_late_callback_during_cleanup_denies_result(self):
        callbacks = []
        def bridge(*args, **kw):
            callbacks.append(kw['create_suspended'])
            callbacks[0]()
        self.bridge.side_effect = bridge
        def cleanup():
            with self.assertRaises(scope.WorkerRunDenied):
                callbacks[0]()
            return True
        self.cleanup.side_effect = cleanup
        with self.assertRaises(scope.WorkerRunDenied):
            self.invoke()
        self.create.assert_called_once_with()
        self.cleanup.assert_called_once_with()

    def test_normal_creation_remains_compatible(self):
        self.bridge.side_effect = lambda *a, **kw: kw['create_suspended']()
        self.assertEqual(self.invoke(), 'EXIT_OBSERVED')
        self.runner._require_drained.assert_called_once_with()
        self.cleanup.assert_called_once_with()
