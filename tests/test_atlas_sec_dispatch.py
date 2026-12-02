"""Owner-side dispatch tests with a synthetic task and no network."""
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import Mock, patch

from nexus_exchange.atlas_sec_dispatch import SecTaskDispatcher
from nexus_exchange.atlas_sec_task import SecTaskOutcome


class SecTaskDispatcherTests(unittest.TestCase):
    def setUp(self):
        self.executor = object()
        self.other = False
        self.halted = False
        self.current = True
        self.deliver = Mock()
        self.task = Mock()
        self.factory = patch('nexus_exchange.atlas_sec_dispatch.SecProviderTask', return_value=self.task)
        self.construct = self.factory.start()
        self.addCleanup(self.factory.stop)
        self.dispatch = SecTaskDispatcher(executor=self.executor, other_busy=lambda: self.other,
                                          halt_check=lambda: self.halted)

    def start(self, **changes):
        args = dict(preview=object(), compiled_archive_path='owned.sqlite3', approved=True,
                    owner_current=lambda: self.current, deliver=self.deliver)
        args.update(changes)
        return self.dispatch.start(**args)

    def test_reserve_until_terminal_and_deliver_once(self):
        cancel = self.start()
        self.assertTrue(self.dispatch.pending())
        self.assertTrue(callable(cancel))
        with self.assertRaises(PermissionError):
            self.start()
        self.task.poll.return_value = SecTaskOutcome('PENDING')
        self.dispatch.poll()
        self.deliver.assert_not_called()
        self.assertTrue(self.dispatch.pending())
        terminal = SecTaskOutcome('COMPLETE')
        self.task.poll.return_value = terminal
        self.dispatch.poll()
        self.dispatch.poll()
        self.assertFalse(self.dispatch.pending())
        self.deliver.assert_called_once_with(terminal)
        self.construct.assert_called_once()
        self.assertIs(self.construct.call_args.kwargs['executor'], self.executor)

    def test_denials_and_failed_construction_leave_slot_free(self):
        for approved in (None, False, 1):
            with self.assertRaises(PermissionError):
                self.start(approved=approved)
        self.other = True
        with self.assertRaises(PermissionError):
            self.start()
        self.other = False
        self.halted = None
        with self.assertRaises(PermissionError):
            self.start()
        self.halted = False
        self.construct.assert_not_called()
        self.construct.side_effect = ValueError('private fixture')
        with self.assertRaises(ValueError):
            self.start()
        self.assertFalse(self.dispatch.pending())

    def test_cancel_retains_slot_and_old_handle_cannot_cancel_next(self):
        cancel = self.start()
        cancel()
        self.task.cancel.assert_called_once()
        self.task.poll.return_value = SecTaskOutcome('PENDING')
        self.dispatch.poll()
        self.assertTrue(self.dispatch.pending())
        self.task.poll.return_value = SecTaskOutcome('DISCARDED')
        self.dispatch.poll()
        previous = self.task
        self.task = Mock()
        self.construct.return_value = self.task
        self.start()
        cancel()
        self.task.cancel.assert_not_called()
        self.assertEqual(previous.cancel.call_count, 1)

    def test_close_denies_new_work_and_suppresses_delivery(self):
        self.start()
        self.dispatch.close()
        self.task.cancel.assert_called_once()
        self.assertTrue(self.dispatch.pending())
        with self.assertRaises(PermissionError):
            self.start()
        self.task.poll.return_value = SecTaskOutcome('DISCARDED')
        self.dispatch.poll()
        self.deliver.assert_not_called()
        self.assertFalse(self.dispatch.pending())

    def test_halt_and_late_scope_change_suppress_completion(self):
        for reason in ('halt', 'scope'):
            with self.subTest(reason=reason):
                self.halted = False
                self.current = True
                self.start()
                self.task.poll.return_value = SecTaskOutcome('COMPLETE')
                if reason == 'halt':
                    self.halted = True
                else:
                    self.current = False
                self.dispatch.poll()
                self.assertEqual(self.deliver.call_args.args[0].state, 'DISCARDED')
                self.assertFalse(self.dispatch.pending())

    def test_owner_only_and_reentrant_admission_is_denied(self):
        with ThreadPoolExecutor(max_workers=1) as worker:
            for action in (self.start, self.dispatch.pending, self.dispatch.poll,
                           self.dispatch.cancel, self.dispatch.close):
                with self.assertRaises(RuntimeError):
                    worker.submit(action).result(timeout=3)
        def construct(**_kwargs):
            self.assertTrue(self.dispatch.pending())
            with self.assertRaises(PermissionError):
                self.start()
            return self.task
        self.construct.side_effect = construct
        self.start()

    def test_delivery_failure_does_not_leave_slot_reserved(self):
        self.deliver.side_effect = RuntimeError('private fixture')
        self.start()
        self.task.poll.return_value = SecTaskOutcome('COMPLETE')
        self.assertEqual(self.dispatch.poll(), 'DELIVERY_FAILED')
        self.assertFalse(self.dispatch.pending())
