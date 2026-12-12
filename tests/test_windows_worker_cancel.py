import threading
import unittest
from unittest.mock import Mock

from nexus_exchange.windows_worker_cancel import _CancellationLatch


class CancellationLatchTests(unittest.TestCase):
    def test_foreign_request_latches_without_reading_durable_state(self):
        durable = Mock(return_value=False)
        latch = _CancellationLatch(durable)
        worker = threading.Thread(target=latch.request)
        worker.start()
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertIs(latch.halted(), True)
        durable.assert_not_called()
        latch.request()
        self.assertIs(latch.halted(), True)

    def test_owner_rechecks_durable_state_and_never_unhalts(self):
        durable = Mock(side_effect=[False, True, False])
        latch = _CancellationLatch(durable)
        self.assertIs(latch.halted(), False)
        self.assertIs(latch.halted(), True)
        self.assertIs(latch.halted(), True)
        self.assertEqual(durable.call_count, 2)

    def test_unknown_or_failed_durable_state_latches(self):
        for value in (None, 0, 'false', RuntimeError('private')):
            with self.subTest(value=value):
                durable = Mock(side_effect=[value, False])
                latch = _CancellationLatch(durable)
                self.assertIs(latch.halted(), True)
                self.assertIs(latch.halted(), True)
                durable.assert_called_once_with()

    def test_foreign_poll_denied_without_touching_durable_callback(self):
        durable = Mock(return_value=False)
        latch = _CancellationLatch(durable)
        results = []

        def foreign():
            try:
                results.append(latch.halted())
            except PermissionError:
                results.append('denied')

        worker = threading.Thread(target=foreign)
        worker.start()
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(results, ['denied'])
        durable.assert_not_called()
        self.assertIs(latch.halted(), False)

    def test_cancel_during_durable_read_is_observed(self):
        entered, released = threading.Event(), threading.Event()

        def durable():
            entered.set()
            if not released.wait(2):
                raise RuntimeError('fixture timeout')
            return False

        latch = _CancellationLatch(durable)
        outcomes = []

        def cancel():
            outcomes.append(entered.wait(2))
            latch.request()
            released.set()

        worker = threading.Thread(target=cancel)
        worker.start()
        try:
            self.assertIs(latch.halted(), True)
        finally:
            released.set()
            worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(outcomes, [True])

    def test_reentrant_poll_latches_and_rejects_false_result(self):
        def durable():
            self.assertIs(latch.halted(), True)
            return False

        latch = _CancellationLatch(durable)
        self.assertIs(latch.halted(), True)
        self.assertIs(latch.halted(), True)

    def test_interrupted_read_latches_before_propagation(self):
        durable = Mock(side_effect=[KeyboardInterrupt(), False])
        latch = _CancellationLatch(durable)
        with self.assertRaises(KeyboardInterrupt):
            latch.halted()
        self.assertIs(latch.halted(), True)
        durable.assert_called_once_with()

    def test_invalid_callback_rejected(self):
        with self.assertRaises(TypeError):
            _CancellationLatch(None)
