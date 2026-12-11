"""Synthetic owner/worker boundary tests; no provider access."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
from threading import Event, get_ident
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from nexus_exchange import atlas_sec_provider as provider
from nexus_exchange.atlas_sec_task import SecProviderTask
from nexus_exchange.organization_memory import ClaimReceipt

NOW = datetime(2026, 1, 2, tzinfo=timezone.utc)
KEY = sha256(b'["NEXUS-SEC-CIK","123"]').hexdigest()
RECEIPT = ClaimReceipt('a'*64, 'b'*64, 'c'*64, NOW, ((KEY, 'NEXUS-SEC-CIK', 'supplier'),))
PREVIEW = provider.prepare_sec_provider_consent(selected_receipt=RECEIPT,
    organization_key=KEY, declared_cik='123', requester_organization='Synthetic Review LLC',
    requester_email='review@example.test')
RESULT = provider.SecProviderReview(RECEIPT.opportunity_key, RECEIPT.manifest_sha256,
    RECEIPT.observation_sha256, KEY, 'supplier', PREVIEW.endpoint, 'd'*64, NOW, ('SOURCE_ASSERTIONS_ONLY',))


class SecProviderTaskTests(unittest.TestCase):
    def setUp(self):
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.addCleanup(self.executor.shutdown, wait=True, cancel_futures=True)
        self.owner = get_ident()
        self.valid = True
        self.halt = Event()
        self.entered = Event()
        self.release = Event()
        self.addCleanup(self.release.set)
        self.calls = 0

    def current(self):
        self.assertEqual(get_ident(), self.owner)
        return self.valid

    def task(self, **kwargs):
        args = dict(executor=self.executor, preview=PREVIEW, compiled_archive_path='owned.sqlite3',
                    approved=True, halt_check=self.halt.is_set, owner_current=self.current)
        args.update(kwargs)
        return SecProviderTask(**args)

    def worker(self, **kwargs):
        self.assertNotEqual(get_ident(), self.owner)
        self.calls += 1
        self.entered.set()
        if not self.release.wait(3):
            raise RuntimeError('fixture timed out')
        if kwargs['halt_check']() is not False:
            raise PermissionError('cancelled')
        return RESULT

    def done(self, task):
        end = monotonic() + 3
        while monotonic() < end:
            outcome = task.poll()
            if outcome.state != 'PENDING':
                return outcome
            sleep(.005)
        self.fail('worker did not drain')

    def test_default_deny_and_forged_preview(self):
        with patch.object(provider, 'review_fetched_sec_evidence') as read:
            for approved in (None, False, 1):
                with self.subTest(approved=approved), self.assertRaises(PermissionError):
                    self.task(approved=approved)
            with self.assertRaises(ValueError):
                self.task(preview=replace(PREVIEW, endpoint='https://example.test'))
            self.valid = False
            with self.assertRaises(PermissionError):
                self.task()
            read.assert_not_called()

    def test_nonblocking_owner_poll_and_exactly_one_result(self):
        with patch.object(provider, 'review_fetched_sec_evidence', side_effect=self.worker) as read:
            task = self.task()
            self.assertTrue(self.entered.wait(2))
            self.assertEqual(task.poll().state, 'PENDING')
            self.release.set()
            outcome = self.done(task)
            self.assertEqual(outcome.state, 'COMPLETE')
            self.assertEqual(outcome.result, RESULT)
            self.assertEqual(task.poll().state, 'CONSUMED')
            read.assert_called_once()
            self.assertEqual(read.call_args.kwargs['requester_email'], PREVIEW.requester_email)
            self.assertNotIn(PREVIEW.requester_email, repr(task))

    def test_invalidated_or_halted_worker_drains_without_publication(self):
        for reason in ('scope', 'halt', 'cancel'):
            with self.subTest(reason=reason):
                self.valid = True
                self.halt.clear()
                self.entered.clear()
                self.release.clear()
                with patch.object(provider, 'review_fetched_sec_evidence', side_effect=self.worker):
                    task = self.task()
                    self.assertTrue(self.entered.wait(2))
                    if reason == 'scope':
                        self.valid = False
                    elif reason == 'halt':
                        self.halt.set()
                    else:
                        task.cancel()
                    self.assertEqual(task.poll().state, 'PENDING')
                    self.valid = True
                    self.halt.clear()
                    self.release.set()
                    outcome = self.done(task)
                    self.assertEqual(outcome.state, 'DISCARDED')
                    self.assertIsNone(outcome.result)

    def test_queued_cancellation_never_calls_provider(self):
        blocker = self.executor.submit(self.release.wait, 3)
        with patch.object(provider, 'review_fetched_sec_evidence') as read:
            task = self.task()
            task.cancel()
            self.release.set()
            blocker.result(timeout=3)
            self.assertEqual(self.done(task).state, 'DISCARDED')
            read.assert_not_called()

    def test_wrong_scope_and_exception_are_redacted(self):
        for value in (replace(RESULT, organization_key='e'*64), RuntimeError(PREVIEW.requester_email)):
            with self.subTest(kind=type(value)), patch.object(provider, 'review_fetched_sec_evidence') as read:
                if isinstance(value, Exception):
                    read.side_effect = value
                else:
                    read.return_value = value
                outcome = self.done(self.task())
                self.assertEqual(outcome.state, 'REJECTED')
                self.assertIsNone(outcome.result)
                self.assertNotIn(PREVIEW.requester_email, repr(outcome))

    def test_non_owner_cannot_poll_or_cancel(self):
        with patch.object(provider, 'review_fetched_sec_evidence', side_effect=self.worker):
            task = self.task()
            self.assertTrue(self.entered.wait(2))
            with ThreadPoolExecutor(max_workers=1) as other:
                for action in (task.poll, task.cancel):
                    with self.assertRaises(RuntimeError):
                        other.submit(action).result(timeout=3)
            self.release.set()
            self.assertEqual(self.done(task).state, 'COMPLETE')

    def test_late_scope_change_discards_finished_result(self):
        with patch.object(provider, 'review_fetched_sec_evidence', return_value=RESULT):
            task = self.task()
            self.executor.submit(lambda: None).result(timeout=3)
            self.valid = False
            self.assertEqual(task.poll().state, 'DISCARDED')
