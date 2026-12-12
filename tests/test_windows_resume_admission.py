"""Owned synthetic lifecycle; no native process is created or resumed."""
import threading
import unittest

from nexus_exchange.windows_worker_job import _Job, JobDenied


class OwnedJob:
    def __init__(self):
        self.members = 1
        self.suspended = 1
        self.halted = False
        self.closed = False
        self.resumes = []
        self.job = _Job(self, 10)
        self.job.adopt_created_member(20, contains=self.contains)

    def contains(self, job, process):
        return job == 10 and process == 20 and not self.closed and self.members == 1

    def active(self, job):
        if job != 10 or self.closed:
            raise OSError('invalid synthetic handle')
        return self.members

    def terminate(self, job):
        self.members = 0

    def close(self, job):
        self.closed = True

    def exited(self, process):
        return process == 20 and self.members == 0

    def resume(self, thread):
        self.resumes.append(thread)
        old = self.suspended
        self.suspended = max(0, old - 1)
        return old

    def bind(self, **changes):
        opts = dict(contains=self.contains, resume=self.resume, halt_check=lambda: self.halted)
        opts.update(changes)
        return self.job._bind_created_resume(20, 30, **opts)


class ResumeAdmissionTests(unittest.TestCase):
    def test_requires_exit_observer_then_exactly_one_resume_and_drain(self):
        owned = OwnedJob()
        with self.assertRaises(JobDenied):
            owned.bind()
        observe = owned.job._bind_exit_observer(20, exited=owned.exited)
        launch = owned.bind()
        self.assertEqual(owned.suspended, 1)
        self.assertIsNone(launch(approved=True))
        self.assertEqual(owned.suspended, 0)
        with self.assertRaises(JobDenied):
            launch(approved=True)
        with self.assertRaises(JobDenied):
            owned.bind()
        owned.job.terminate()
        owned.job.wait_empty(100)
        self.assertIs(observe(), True)
        self.assertEqual(owned.resumes, [30])
        owned.job.close()

    def test_consent_and_halt_denials_consume_bound_invocation(self):
        for approved, halted in ((False, False), (1, False), (True, True), (True, None), (True, 0)):
            with self.subTest(approved=approved, halted=halted):
                owned = OwnedJob()
                owned.job._bind_exit_observer(20, exited=owned.exited)
                launch = owned.bind()
                owned.halted = halted
                with self.assertRaises(JobDenied):
                    launch(approved=approved)
                owned.halted = False
                with self.assertRaises(JobDenied):
                    launch(approved=True)
                self.assertEqual(owned.resumes, [])

    def test_membership_change_or_halt_during_preflight_prevents_resume(self):
        for change in ('membership', 'halt', 'close'):
            with self.subTest(change=change):
                owned = OwnedJob()
                owned.job._bind_exit_observer(20, exited=owned.exited)
                def contains(job, process):
                    if change == 'membership':
                        owned.members = 2
                    elif change == 'halt':
                        owned.halted = True
                    else:
                        owned.job.close()
                    return True
                launch = owned.bind(contains=contains)
                with self.assertRaises(JobDenied):
                    launch(approved=True)
                self.assertEqual(owned.resumes, [])

    def test_ambiguous_resume_is_not_retried_and_cleanup_remains_available(self):
        for result in (0, 2, True, None, 0xffffffff):
            with self.subTest(result=result):
                owned = OwnedJob()
                observe = owned.job._bind_exit_observer(20, exited=owned.exited)
                def resume(thread):
                    owned.resumes.append(thread)
                    return result
                launch = owned.bind(resume=resume)
                with self.assertRaisesRegex(JobDenied, '^JOB_RESUME_UNCONFIRMED$'):
                    launch(approved=True)
                with self.assertRaises(JobDenied):
                    launch(approved=True)
                owned.job.terminate()
                self.assertIs(observe(), True)
                self.assertEqual(owned.resumes, [30])

    def test_halt_after_resume_requires_cleanup(self):
        owned = OwnedJob()
        observe = owned.job._bind_exit_observer(20, exited=owned.exited)
        def resume(thread):
            result = owned.resume(thread)
            owned.halted = True
            return result
        launch = owned.bind(resume=resume)
        with self.assertRaisesRegex(JobDenied, '^JOB_RESUME_UNCONFIRMED$'):
            launch(approved=True)
        owned.job.terminate()
        self.assertTrue(observe())
        self.assertEqual(owned.resumes, [30])

    def test_cross_thread_and_reentrant_resume_denied(self):
        owned = OwnedJob()
        owned.job._bind_exit_observer(20, exited=owned.exited)
        def resume(thread):
            with self.assertRaises(JobDenied):
                launch(approved=True)
            return owned.resume(thread)
        launch = owned.bind(resume=resume)
        errors = []
        def other():
            try:
                launch(approved=True)
            except JobDenied as exc:
                errors.append(str(exc))
        worker = threading.Thread(target=other)
        worker.start()
        worker.join()
        self.assertEqual(len(errors), 1)
        self.assertEqual(owned.resumes, [])
        launch(approved=True)
        self.assertEqual(owned.resumes, [30])

    def test_wrong_handles_and_terminated_job_denied(self):
        owned = OwnedJob()
        owned.job._bind_exit_observer(20, exited=owned.exited)
        callbacks = dict(contains=owned.contains, resume=owned.resume, halt_check=lambda: False)
        for process, thread in ((21, 30), (20, True), (20, 0), (True, 30)):
            with self.subTest(process=process, thread=thread), self.assertRaises(JobDenied):
                owned.job._bind_created_resume(process, thread, **callbacks)
        owned.job.terminate()
        with self.assertRaises(JobDenied):
            owned.bind()
        self.assertEqual(owned.resumes, [])


if __name__ == '__main__':
    unittest.main()
