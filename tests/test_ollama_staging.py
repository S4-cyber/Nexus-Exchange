import unittest
from hashlib import sha256
from unittest.mock import Mock, patch

from nexus_exchange import ollama_staging as staging


class StagingTests(unittest.TestCase):
    def setUp(self):
        self.ticket = dict(plan_id='a'*64, reservation_id='b'*64,
                           request_sha256='c'*64, attempt=1)
        self.body = b'owned synthetic request'
        self.pin = sha256(self.body).hexdigest()
        self.receipt = dict(state='CLAIM_RECORDED', body_sha256=self.pin,
                            request_sha256=self.ticket['request_sha256'],
                            reservation_id=self.ticket['reservation_id'])
        self.db, self.store = object(), Mock()
        self.halt = Mock(return_value=False)
        self.claim = Mock(return_value=(dict(request_sha256=self.ticket['request_sha256']), self.body))
        self.inspect = Mock(return_value=self.receipt)
        for name, replacement in [('claim_armed_generate', self.claim),
                                  ('inspect_armed_dispatch', self.inspect)]:
            p = patch.object(staging, name, replacement)
            p.start()
            self.addCleanup(p.stop)

    def stage(self, **changes):
        opts = dict(now=object(), approved=True, halt_check=self.halt)
        return staging.claim_and_stage_generate(self.db, self.store, self.ticket,
            {}, {}, 'qwen3:4b', 'd'*64, **dict(opts, **changes))

    def test_exact_frame_and_pinned_ticket(self):
        frame, pin = self.stage()
        self.assertEqual(pin, self.pin)
        self.assertEqual(staging.open_staged_generate(frame, self.ticket, pin), self.body)
        self.claim.assert_called_once()
        self.store.require_reserved_ticket.assert_called_once_with(self.ticket)
        self.assertEqual(self.inspect.call_count, 2)
        self.assertEqual(self.halt.call_count, 2)
        self.assertIsNot(self.claim.call_args.args[2], self.ticket)

    def test_frame_truncation_extension_and_every_byte_drift(self):
        frame, pin = self.stage()
        for raw in (frame[:-1], frame+b'x', b'', bytearray(frame)):
            with self.subTest(kind=type(raw)), self.assertRaises(ValueError):
                staging.open_staged_generate(raw, self.ticket, pin)
        for i in range(len(frame)):
            bad = frame[:i]+bytes([frame[i]^1])+frame[i+1:]
            with self.subTest(offset=i), self.assertRaises(ValueError):
                staging.open_staged_generate(bad, self.ticket, pin)

    def test_independent_ticket_and_digest_required(self):
        frame, pin = self.stage()
        for change in (dict(plan_id='e'*64), dict(request_sha256='e'*64),
                       dict(reservation_id='e'*64), dict(attempt=2), dict(attempt=True),
                       dict(extra=True)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                staging.open_staged_generate(frame, dict(self.ticket, **change), pin)
        for bad in ('f'*64, pin.upper(), None):
            with self.subTest(pin=bad), self.assertRaises(ValueError):
                staging.open_staged_generate(frame, self.ticket, bad)

    def test_consent_and_halt_precede_claim(self):
        for consent in (False, None, 1):
            with self.subTest(consent=consent), self.assertRaises(PermissionError):
                self.stage(approved=consent)
        for stopped in (True, None, 0):
            self.halt.return_value = stopped
            with self.subTest(stopped=stopped), self.assertRaises(PermissionError):
                self.stage()
        self.claim.assert_not_called()

    def test_missing_or_changed_claim_denies_staging(self):
        for bad in (dict(self.receipt, state='NO_CLAIM_RECORDED'),
                    dict(self.receipt, body_sha256='e'*64),
                    dict(self.receipt, request_sha256='e'*64),
                    dict(self.receipt, reservation_id='e'*64)):
            self.inspect.return_value = bad
            with self.subTest(bad=bad), self.assertRaises(PermissionError):
                self.stage()
        self.store.require_reserved_ticket.assert_not_called()
        self.inspect.side_effect = [self.receipt, dict(self.receipt, body_sha256='e'*64)]
        with self.assertRaises(PermissionError):
            self.stage()

    def test_halt_or_ledger_drift_after_claim_denies(self):
        self.halt.side_effect = [False, True]
        with self.assertRaises(PermissionError):
            self.stage()
        self.claim.assert_called_once()
        self.halt.side_effect = None
        self.store.require_reserved_ticket.side_effect = PermissionError('stale')
        with self.assertRaises(PermissionError):
            self.stage()

    def test_bounds_and_request_identity(self):
        for body in (b'', bytearray(b'x'), b'x'*98305):
            self.claim.return_value = (dict(request_sha256=self.ticket['request_sha256']), body)
            with self.subTest(body_type=type(body)), self.assertRaises(ValueError):
                self.stage()
        self.claim.return_value = (dict(request_sha256='e'*64), self.body)
        with self.assertRaises(ValueError):
            self.stage()
        self.inspect.assert_not_called()

    def test_claim_failure_is_not_retried(self):
        self.claim.side_effect = PermissionError('claim already exists')
        with self.assertRaises(PermissionError):
            self.stage()
        self.claim.assert_called_once()
        self.inspect.assert_not_called()
