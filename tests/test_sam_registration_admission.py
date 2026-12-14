from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from nexus_exchange.sam_registration_admission import preview_admission, reserve_and_claim
from nexus_exchange.sam_registration_key import RegistrationKeyVault
from nexus_exchange.sam_registration_seal import SealedRegistrationBudget

NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)
UEI = 'ZZZZ12345678'
KEY = 'synthetic-key-123'
SECRET = b'k' * 32
PERMIT = dict(approved=True, quota_confirmed=True, halt_check=lambda: False)


class AtomicAdmissionTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.budget = SealedRegistrationBudget(self.root)
        vault = RegistrationKeyVault(self.root)
        for name, options in [('initialize', dict(side_effect=lambda **kw: vault.path.touch(exist_ok=False))),
                              ('load', dict(return_value=SECRET))]:
            mock = patch.object(RegistrationKeyVault, name, **options)
            mock.start()
            self.addCleanup(mock.stop)
        self.budget.initialize(approved=True)

    def preview(self, now=NOW):
        return preview_admission(self.budget, UEI, KEY, now)

    def admit(self, pin, now=NOW, **changes):
        return reserve_and_claim(self.budget, UEI, KEY, now, pin=pin,
                                 **dict(PERMIT, **changes))

    def test_atomic_claim_and_restart(self):
        before = self.budget.path.read_bytes()
        pin = self.preview()
        self.assertEqual(before, self.budget.path.read_bytes())
        result = self.admit(pin)
        self.assertIs(result['external_authority'], False)
        self.assertIs(result['dispatch_enabled'], False)
        self.budget = SealedRegistrationBudget(self.root)
        self.assertEqual(self.budget.inspect(NOW)['open_state'], 'CLAIMED')
        self.assertEqual(self.budget.inspect(NOW)['reservation_count'], 1)
        self.assertNotIn(KEY.encode(), self.budget.path.read_bytes())
        self.assertNotIn(UEI.encode(), self.budget.path.read_bytes())
        with self.assertRaises(PermissionError):
            self.admit(pin)
        with self.assertRaises(PermissionError):
            self.budget.claim(result['token'], NOW, task=result['task'],
                              binding=result['binding'], **PERMIT)

    def test_completed_intervening_attempt_invalidates_pin(self):
        pin = self.preview()
        scope = self.budget.preview_scope(UEI, KEY)
        token = self.budget.reserve(NOW, **scope, **PERMIT)
        self.budget.finish(token, NOW, 'FAILED', **scope)
        later = NOW + timedelta(seconds=60)
        before = self.budget.path.read_bytes()
        with self.assertRaises(PermissionError):
            self.admit(pin, later)
        self.assertEqual(before, self.budget.path.read_bytes())
        self.admit(self.preview(later), later)

    def test_scope_and_pin_substitution_denied(self):
        pin = self.preview()
        before = self.budget.path.read_bytes()
        for uei, key, supplied in [('YYYY12345678', KEY, pin),
                                   (UEI, KEY + '-new', pin), (UEI, KEY, '0' * 64)]:
            with self.assertRaises(PermissionError):
                reserve_and_claim(self.budget, uei, key, NOW, pin=supplied, **PERMIT)
        self.assertEqual(before, self.budget.path.read_bytes())

    def test_halt_after_insert_rolls_back(self):
        pin = self.preview()
        before = self.budget.path.read_bytes()
        states = iter([False, False, True])
        with self.assertRaises(PermissionError):
            self.admit(pin, halt_check=lambda: next(states))
        self.assertEqual(before, self.budget.path.read_bytes())
        self.assertEqual(self.budget.inspect(NOW)['reservation_count'], 0)

    def test_no_quota_or_consent_denied(self):
        pin = self.preview()
        for changes in [dict(approved=1), dict(quota_confirmed=None), dict(halt_check=lambda: None)]:
            with self.assertRaises(PermissionError):
                self.admit(pin, **changes)
        self.assertEqual(self.budget.inspect(NOW)['reservation_count'], 0)

    def test_one_winner_under_concurrent_claim(self):
        pin = self.preview()
        def attempt():
            try:
                reserve_and_claim(SealedRegistrationBudget(self.root), UEI, KEY, NOW,
                                  pin=pin, **PERMIT)
                return True
            except PermissionError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: attempt(), range(2)))
        self.assertEqual(sorted(outcomes), [False, True])
        self.assertEqual(self.budget.inspect(NOW)['reservation_count'], 1)

    def test_cooldown_and_lifetime_limit(self):
        for attempt in range(3):
            now = NOW + timedelta(days=attempt)
            result = self.admit(self.preview(now), now)
            scope = {k: result[k] for k in ('task', 'binding')}
            self.budget.finish(result['token'], now, 'FAILED', **scope)
            with self.assertRaises(PermissionError):
                self.preview(now + timedelta(seconds=59))
        with self.assertRaises(PermissionError):
            self.preview(NOW + timedelta(days=4))

    def test_recovery_sidecar_denied_without_removal(self):
        pin = self.preview()
        sidecar = self.budget.path.with_name(self.budget.path.name + '-journal')
        sidecar.write_bytes(b'fixture')
        with self.assertRaises(PermissionError):
            self.admit(pin)
        self.assertEqual(sidecar.read_bytes(), b'fixture')

    def test_pinned_consent_claim_and_replay(self):
        from nexus_exchange.sam_pinned_consent import PinnedRegistrationConsent
        consent = PinnedRegistrationConsent(self.budget, lambda: 1, lambda: False,
                                             clock=lambda: 0)
        token = consent.prepare(UEI, KEY, NOW)
        kwargs = dict(uei=UEI, api_key=KEY, now=NOW, confirmed=True, quota_confirmed=True)
        result = consent.consume_and_claim(token, **kwargs)
        self.assertIs(result['dispatch_enabled'], False)
        self.assertIs(result['external_authority'], False)
        with self.assertRaises(PermissionError):
            consent.consume_and_claim(token, **kwargs)
        self.assertEqual(self.budget.inspect(NOW)['reservation_count'], 1)

    def test_pinned_consent_rejects_intervening_completed_attempt(self):
        from nexus_exchange.sam_pinned_consent import PinnedRegistrationConsent
        consent = PinnedRegistrationConsent(self.budget, lambda: 1, lambda: False,
                                             clock=lambda: 0)
        token = consent.prepare(UEI, KEY, NOW)
        result = self.admit(self.preview())
        self.budget.finish(result['token'], NOW, 'FAILED',
                           task=result['task'], binding=result['binding'])
        later = NOW + timedelta(seconds=60)
        before = self.budget.path.read_bytes()
        kwargs = dict(uei=UEI, api_key=KEY, now=later, confirmed=True, quota_confirmed=True)
        with self.assertRaises(PermissionError):
            consent.consume_and_claim(token, **kwargs)
        with self.assertRaises(PermissionError):
            consent.consume_and_claim(token, **kwargs)
        self.assertEqual(before, self.budget.path.read_bytes())
