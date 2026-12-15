import unittest

from nexus_exchange.cycle_timer import CycleTimer


class Queue:
    """Asynchronous owner-thread timer double; retain callbacks for stale-delivery tests."""
    def __init__(self):
        self.callbacks = {}
        self.cancelled = []
        self.fail = False
        self.cancel_fail = False

    def after(self, delay, callback):
        if self.fail:
            raise RuntimeError("timer unavailable")
        handle = str(len(self.callbacks) + 1)
        self.callbacks[handle] = (delay, callback)
        return handle

    def cancel(self, handle):
        self.cancelled.append(handle)
        if self.cancel_fail:
            raise RuntimeError("cancel unavailable")

    def fire(self, handle):
        self.callbacks[handle][1]()


class CycleTimerTests(unittest.TestCase):
    def setUp(self):
        self.queue = Queue()
        self.timer = CycleTimer(self.queue.after, self.queue.cancel)
        self.calls = []

    def test_duplicate_arm_denied_without_replacing_pending_work(self):
        self.timer.schedule(3600000, lambda: self.calls.append("first"))
        with self.assertRaises(RuntimeError):
            self.timer.schedule(1, lambda: self.calls.append("second"))
        self.assertTrue(self.timer.pending)
        self.assertEqual(len(self.queue.callbacks), 1)
        self.queue.fire("1")
        self.assertEqual(self.calls, ["first"])
        self.assertFalse(self.timer.pending)

    def test_cancelled_callback_cannot_clear_or_start_new_cycle(self):
        self.timer.schedule(3600000, lambda: self.calls.append("old"))
        self.timer.cancel()
        self.timer.schedule(1000, lambda: self.calls.append("new"))
        self.queue.fire("1")
        self.assertTrue(self.timer.pending)
        self.assertEqual(self.calls, [])
        self.queue.fire("2")
        self.queue.fire("2")
        self.assertEqual(self.calls, ["new"])
        self.assertFalse(self.timer.pending)
        self.assertEqual(self.queue.cancelled, ["1"])

    def test_rearms_for_many_cycles_and_never_replays_old_callbacks(self):
        def run():
            self.assertFalse(self.timer.pending)
            self.calls.append(len(self.calls))
            if len(self.calls) < 1000:
                self.timer.schedule(3600000, run)
        self.timer.schedule(1, run)
        for i in range(1, 1001):
            self.queue.fire(str(i))
            self.queue.fire(str(i))
        self.assertEqual(self.calls, list(range(1000)))
        self.assertFalse(self.timer.pending)
        self.assertEqual(len(self.queue.callbacks), 1000)

    def test_cancel_failure_still_invalidates_callback(self):
        self.timer.schedule(1, lambda: self.calls.append("old"))
        self.queue.cancel_fail = True
        with self.assertRaises(RuntimeError):
            self.timer.cancel()
        self.assertFalse(self.timer.pending)
        self.queue.fire("1")
        self.assertEqual(self.calls, [])
        self.timer.cancel()

    def test_schedule_failure_clears_pending_and_can_recover(self):
        self.queue.fail = True
        with self.assertRaises(RuntimeError):
            self.timer.schedule(1, lambda: self.calls.append("failed"))
        self.assertFalse(self.timer.pending)
        self.queue.fail = False
        self.timer.schedule(1, lambda: self.calls.append("recovered"))
        self.queue.fire("1")
        self.assertEqual(self.calls, ["recovered"])

    def test_invalid_schedule_has_no_effect(self):
        for invalid in (None, True, 0, -1, 1.5):
            with self.subTest(delay=invalid), self.assertRaises(ValueError):
                self.timer.schedule(invalid, lambda: None)
        with self.assertRaises(ValueError):
            self.timer.schedule(1, None)
        self.assertFalse(self.timer.pending)
        self.assertEqual(self.queue.callbacks, {})


if __name__ == "__main__":
    unittest.main()
