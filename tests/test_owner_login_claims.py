"""Synthetic owner observations only; no real identity provider or dispatch."""
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Thread
from unittest import TestCase
from unittest.mock import patch

from nexus_exchange.governor import Action
from nexus_exchange.owner_authorization_epoch import OwnerAuthorizationEpoch, _SCHEMA
from nexus_exchange.owner_review_consent import ReviewScope
from nexus_exchange.owner_review_coordinator import AuthenticatedOwner, OwnerReviewCoordinator


class OwnerLoginClaimTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'owner.sqlite3'
        self.epoch = OwnerAuthorizationEpoch(self.path)
        self.subject = 'a' * 32
        self.login = 'b' * 32
        self.epoch.initialize(self.subject)
        self.epoch.change(self.subject, expected=1, enabled=True)
        self.scope = ReviewScope(Action.DRAFT, 'c'*32, 'd'*64, 'e'*64)

    def coordinator(self, login=None, generation=2, **kwargs):
        return OwnerReviewCoordinator(OwnerAuthorizationEpoch(self.path),
                                      lambda: AuthenticatedOwner(self.subject, login or self.login, generation),
                                      lambda: 7, **kwargs)

    def test_reopen_and_logout_do_not_reissue_login(self):
        first = self.coordinator()
        first.start()
        first.logout()
        with self.assertRaises(PermissionError):
            self.coordinator().start()
        fresh = self.coordinator('f'*32)
        fresh.start()
        token = fresh.prepare(self.scope)
        self.assertEqual(fresh.confirm(token, scope=self.scope, confirmed=True),
                         {'review_matched': True, 'external_authority': False, 'dispatch_enabled': False})

    def test_competing_coordinators_claim_once(self):
        barrier = Barrier(2)
        results = []
        def worker():
            c = self.coordinator()
            barrier.wait(timeout=3)
            try:
                c.start()
                results.append('issued')
            except PermissionError:
                results.append('denied')
        threads = [Thread(target=worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(5)
            self.assertFalse(thread.is_alive())
        self.assertCountEqual(results, ['issued', 'denied'])

    def test_failed_issuance_after_claim_still_burns_login(self):
        with self.assertRaises(PermissionError):
            self.coordinator(clock=lambda: -1).start()
        with self.assertRaises(PermissionError):
            self.coordinator().start()

    def test_revocation_and_generation_scoped_retention(self):
        self.coordinator().start()
        self.epoch.change(self.subject, expected=2, enabled=False)
        with self.assertRaises(PermissionError):
            self.coordinator().start()
        self.epoch.change(self.subject, expected=3, enabled=True)
        with self.assertRaises(PermissionError):
            self.coordinator().start()
        self.coordinator('f'*32, generation=4).start()
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM owner_login_claim').fetchone(), (1,))

    def test_bounded_capacity_never_evicts_live_generation(self):
        with patch('nexus_exchange.owner_authorization_epoch._MAX_LOGIN_CLAIMS', 2, create=True):
            self.coordinator().start()
            self.coordinator('f'*32).start()
            with self.assertRaises(PermissionError):
                self.coordinator('1'*32).start()
            with self.assertRaises(PermissionError):
                self.coordinator().start()
        self.epoch.change(self.subject, expected=2, enabled=False)
        self.epoch.change(self.subject, expected=3, enabled=True)
        self.coordinator('1'*32, generation=4).start()

    def test_legacy_store_requires_explicit_disabled_upgrade(self):
        legacy = self.path.with_name('legacy.sqlite3')
        with closing(sqlite3.connect(legacy)) as db, db:
            db.execute(_SCHEMA)
            db.execute('INSERT INTO owner_epoch VALUES (1, ?, 2, 1)', (self.subject,))
        old = OwnerAuthorizationEpoch(legacy)
        c = OwnerReviewCoordinator(old, lambda: AuthenticatedOwner(self.subject, self.login, 2), lambda: 7)
        with self.assertRaises(PermissionError):
            c.start()
        with self.assertRaises(PermissionError):
            old.upgrade_login_claims(self.subject, expected=2)
        old.change(self.subject, expected=2, enabled=False)
        with self.assertRaises(PermissionError):
            old.change(self.subject, expected=3, enabled=True)
        old.upgrade_login_claims(self.subject, expected=3)
        self.assertEqual(old.current(self.subject), (3, False))
        old.change(self.subject, expected=3, enabled=True)
        c = OwnerReviewCoordinator(old, lambda: AuthenticatedOwner(self.subject, 'f'*32, 4), lambda: 7)
        c.start()

    def test_malformed_login_and_unexpected_schema_deny(self):
        for value in (True, 'x'*32, 'a'*31, 'a'*33):
            with self.subTest(value=value), self.assertRaises(PermissionError):
                self.epoch.claim_login(self.subject, expected=2, login=value)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('CREATE TABLE unexpected (id INTEGER)')
        with self.assertRaises(PermissionError):
            self.coordinator().start()

    def test_missing_claim_table_invalidates_pending_review(self):
        c = self.coordinator()
        c.start()
        token = c.prepare(self.scope)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('DROP TABLE owner_login_claim')
        with self.assertRaises(PermissionError):
            c.confirm(token, scope=self.scope, confirmed=True)
        with self.assertRaises(PermissionError):
            self.coordinator().start()
