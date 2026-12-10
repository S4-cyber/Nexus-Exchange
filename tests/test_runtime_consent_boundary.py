"""Isolate RuntimeGuard's consent entrypoints with synthetic owner callbacks."""
from threading import get_ident
from types import SimpleNamespace
from unittest import TestCase

from nexus_exchange.runtime_guard import RuntimeGuard


class RuntimeConsentBoundaryTests(TestCase):
    def setUp(self):
        self.guard = RuntimeGuard.__new__(RuntimeGuard)
        self.guard._closed = False
        self.guard._lock = SimpleNamespace(closed=False)
        self.guard._owner_thread = get_ident()
        self.guard._sam_consent = None
        self.guard._sam_consent_busy = False
        self.task, self.binding = 'a' * 32, 'b' * 64
        self.uei, self.key = 'ZZZZ12345678', 'synthetic-key'
        self.phase = None
        self.callback = None
        self.guard._sam_consent_revision = self.state
        self.guard.preview_sam_registration_scope = self.scope

    def state(self):
        if self.phase == 'state':
            self.callback()
        return 1

    def scope(self, uei, key):
        if self.phase == 'scope':
            self.callback()
        return dict(task=self.task, binding=self.binding,
                    external_authority=False, dispatch_enabled=False)

    def prepare(self, canonical):
        if canonical:
            return self.guard.prepare_canonical_sam_registration_consent(self.uei, self.key)
        return self.guard.prepare_sam_registration_consent(self.task, self.binding)

    def consume(self, canonical, token):
        if canonical:
            return self.guard.consume_canonical_sam_registration_consent(
                token, uei=self.uei, api_key=self.key, confirmed=True)
        return self.guard.consume_sam_registration_consent(
            token, task=self.task, binding=self.binding, confirmed=True)

    def nested(self):
        phase, self.phase = self.phase, None
        try:
            for canonical in (False, True):
                with self.assertRaisesRegex(PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
                    self.prepare(canonical)
                with self.assertRaisesRegex(PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
                    self.consume(canonical, 'c' * 32)
        finally:
            self.phase = phase

    def test_prepare_blocks_cross_instance_reentry(self):
        self.callback = self.nested
        for canonical, phase in ((False, 'state'), (True, 'state'), (True, 'scope')):
            with self.subTest(canonical=canonical, phase=phase):
                self.phase = phase
                token = self.prepare(canonical)
                self.phase = None
                self.assertTrue(self.consume(canonical, token)['consent_matched'])

    def test_consume_blocks_cross_instance_reentry(self):
        self.callback = self.nested
        for canonical, phase in ((False, 'state'), (True, 'state'), (True, 'scope')):
            with self.subTest(canonical=canonical, phase=phase):
                token = self.prepare(canonical)
                self.phase = phase
                self.assertEqual(self.consume(canonical, token), dict(consent_matched=True,
                    external_authority=False, dispatch_enabled=False))
                self.phase = None
                self.assertIsNone(self.guard._sam_consent)

    def test_uncaught_reentry_burns_preview_and_releases_guard(self):
        token = self.prepare(True)
        def reenter():
            self.phase = None
            self.prepare(False)
        self.callback = reenter
        self.phase = 'scope'
        with self.assertRaisesRegex(PermissionError, '^SAM_CONSENT_NOT_MATCHED$'):
            self.consume(True, token)
        self.assertIsNone(self.guard._sam_consent)
        with self.assertRaises(PermissionError):
            self.consume(True, token)
        self.assertTrue(self.consume(False, self.prepare(False))['consent_matched'])
