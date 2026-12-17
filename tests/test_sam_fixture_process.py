import os
import time
import unittest
from unittest.mock import Mock, patch

from nexus_exchange import sam_fixture_process as worker


def _hang(slot):
    time.sleep(60)


def _bad(slot):
    slot[:] = b'x' * len(slot)


def _crash(slot):
    raise SystemExit(7)


class FixtureProcessTests(unittest.TestCase):
    def denied(self, reason, **kwargs):
        with self.assertRaises(worker.FixtureDenied) as err:
            worker._supervise(**dict({'halt_check': lambda: False,
                                     'timeout_ms': 12000}, **kwargs))
        self.assertEqual(str(err.exception), reason)

    def test_real_spawn_and_exact_report(self):
        result = worker.run_registration_fixture(approved=True, halt_check=lambda: False)
        self.assertEqual(result['fixture_sha256'], worker._expected().decode('ascii'))
        self.assertNotEqual(result['worker_pid'], os.getpid())
        self.assertTrue(result['worker_exit_observed'])
        for key in ('network_enabled', 'dispatch_enabled', 'external_authority',
                    'issuer_authenticated', 'independently_verified'):
            self.assertIs(result[key], False)
        self.assertNotIn('ABCDEF123456', repr(result))

    def test_denied_before_spawn(self):
        with patch.object(worker.multiprocessing, 'get_context') as context:
            for approval in (None, False, 1):
                with self.assertRaises(worker.FixtureDenied):
                    worker.run_registration_fixture(approved=approval, halt_check=lambda: False)
            self.denied('HALTED_OR_UNKNOWN', halt_check=lambda: None)
            self.denied('HALTED_OR_UNKNOWN', halt_check=lambda: 0)
            self.denied('INVALID_PROCESS_BUDGET', timeout_ms=True)
            context.assert_not_called()

    def test_deadline_joins_child(self):
        self.denied('WORKER_DEADLINE', target=_hang, timeout_ms=250)
        self.assertFalse(worker.multiprocessing.active_children())

    def test_halt_after_start_joins_child(self):
        check = Mock(side_effect=[False, False, True])
        self.denied('HALTED_OR_UNKNOWN', halt_check=check, target=_hang)
        self.assertFalse(worker.multiprocessing.active_children())

    def test_bad_output_rejected(self):
        self.denied('INVALID_FIXTURE_RESULT', target=_bad)

    def test_crash_rejected(self):
        self.denied('WORKER_EXIT_FAILED', target=_crash)

    def test_cleanup_escalates_and_verifies_exit(self):
        process = Mock(pid=123, exitcode=-9)
        process.is_alive.side_effect = [True, True, False]
        process.terminate.side_effect = OSError('private detail')
        worker._cleanup(process)
        process.kill.assert_called_once()
        process.close.assert_called_once()

    def test_cleanup_uncertain_overrides_other_failures(self):
        process = Mock(pid=123, exitcode=None)
        process.is_alive.return_value = False
        with self.assertRaisesRegex(worker.FixtureDenied, '^WORKER_CLEANUP_FAILED$'):
            worker._cleanup(process)
        process.close.assert_not_called()


if __name__ == '__main__':
    unittest.main()
