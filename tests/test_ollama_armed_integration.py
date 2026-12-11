import sqlite3
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from nexus_exchange import advisory_launch_marker as marker
from nexus_exchange.advisory_attempts import AdvisoryAttemptStore
from nexus_exchange.ollama_armed import prepare_armed_generate
from test_context_packet import NOW, snapshot
from test_advisory_current_scope_integration import refresh
from test_local_advisory_integration import MODEL


class ArmedGenerateIntegrationTests(unittest.TestCase):
    def test_real_ledger_and_marker_are_both_required(self):
        original = snapshot(held=True, reference=True)
        current = refresh(original)
        now = NOW + timedelta(microseconds=100)
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)
            db = sqlite3.connect(path / 'events.sqlite3', isolation_level=None)
            try:
                marker.initialize(db)
                with AdvisoryAttemptStore(path / 'local-advisory.sqlite3') as store:
                    reserved = store.reserve(original, MODEL, now=NOW, approved=True, halted=False)
                    ticket = reserved['ticket']
                    token = ticket['reservation_id']
                    before = store.status(original['plan_id'], halted=False)

                    def prepare():
                        return prepare_armed_generate(db, store, ticket, original, current,
                            'qwen3:14b', MODEL, now=now, approved=True, halted=False)

                    with self.assertRaises(PermissionError):
                        prepare()
                    marker.arm(db, token)
                    request, raw = prepare()
                    self.assertEqual(request, reserved['request'])
                    self.assertTrue(raw)
                    self.assertEqual(store.status(original['plan_id'], halted=False), before)
                    marker.require_armed(db, token)
                    store.fail(ticket, 'TIMEOUT', now=now, approved=True, halted=False, worker_drained=True)
                    with self.assertRaises(ValueError):
                        prepare()
                    marker.require_armed(db, token)
            finally:
                db.close()

    def test_real_ledger_dispatch_claim_is_single_use(self):
        from hashlib import sha256
        from nexus_exchange.ollama_armed import initialize_dispatch_claims, claim_armed_generate

        original = snapshot(held=True, reference=True)
        current = refresh(original)
        now = NOW + timedelta(microseconds=100)
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)
            db = sqlite3.connect(path / 'events.sqlite3', isolation_level=None)
            try:
                marker.initialize(db)
                initialize_dispatch_claims(db)
                with AdvisoryAttemptStore(path / 'local-advisory.sqlite3') as store:
                    reserved = store.reserve(original, MODEL, now=NOW, approved=True, halted=False)
                    ticket = reserved['ticket']
                    marker.arm(db, ticket['reservation_id'])
                    before = store.status(original['plan_id'], halted=False)

                    def claim():
                        return claim_armed_generate(db, store, ticket, original, current,
                            'qwen3:14b', MODEL, now=now, approved=True, halted=False)

                    request, raw = claim()
                    self.assertEqual(request, reserved['request'])
                    self.assertEqual(db.execute('SELECT * FROM main.advisory_dispatch_v1').fetchone(),
                        (ticket['reservation_id'], ticket['request_sha256'], sha256(raw).hexdigest()))
                    with self.assertRaises(PermissionError):
                        claim()
                    self.assertEqual(store.status(original['plan_id'], halted=False), before)
                    marker.require_armed(db, ticket['reservation_id'])
            finally:
                db.close()

    def test_real_claim_stages_exact_body_and_cannot_be_reacquired(self):
        from hashlib import sha256
        from nexus_exchange.ollama_armed import initialize_dispatch_claims, inspect_armed_dispatch
        from nexus_exchange.ollama_staging import claim_and_stage_generate, open_staged_generate
        from nexus_exchange.ollama_stage_stream import receive_staged_generate
        from io import BytesIO

        original = snapshot(held=True, reference=True)
        current = refresh(original)
        now = NOW + timedelta(microseconds=100)
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)
            db = sqlite3.connect(path / 'events.sqlite3', isolation_level=None)
            try:
                marker.initialize(db)
                initialize_dispatch_claims(db)
                with AdvisoryAttemptStore(path / 'local-advisory.sqlite3') as store:
                    ticket = store.reserve(original, MODEL, now=NOW, approved=True, halted=False)['ticket']
                    marker.arm(db, ticket['reservation_id'])
                    _, expected = prepare_armed_generate(db, store, ticket, original, current,
                        'qwen3:14b', MODEL, now=now, approved=True, halted=False)
                    before = store.status(original['plan_id'], halted=False)

                    def stage():
                        return claim_and_stage_generate(db, store, ticket, original, current,
                            'qwen3:14b', MODEL, now=now, approved=True, halt_check=lambda: False)

                    frame, pin = stage()
                    receipt = inspect_armed_dispatch(db, ticket)
                    self.assertEqual(pin, receipt['body_sha256'])
                    self.assertEqual(pin, sha256(expected).hexdigest())
                    self.assertEqual(open_staged_generate(frame, ticket, receipt['body_sha256']), expected)
                    with BytesIO(frame) as owned:
                        self.assertEqual(receive_staged_generate(
                            lambda n: owned.read(min(31, n)), ticket, receipt['body_sha256'],
                            halt_check=lambda: False), expected)
                    with BytesIO(frame+b'x') as extra, self.assertRaises(ValueError):
                        receive_staged_generate(extra.read, ticket, receipt['body_sha256'],
                                                halt_check=lambda: False)
                    with self.assertRaises(PermissionError):
                        stage()
                    self.assertEqual(store.status(original['plan_id'], halted=False), before)
                    self.assertEqual(inspect_armed_dispatch(db, ticket), receipt)
                    marker.require_armed(db, ticket['reservation_id'])
            finally:
                db.close()

    def test_halt_after_acquisition_retains_real_claim_without_frame(self):
        from nexus_exchange.ollama_armed import initialize_dispatch_claims, inspect_armed_dispatch
        from nexus_exchange.ollama_staging import claim_and_stage_generate

        original = snapshot(held=True, reference=True)
        current = refresh(original)
        now = NOW + timedelta(microseconds=100)
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)
            db = sqlite3.connect(path / 'events.sqlite3', isolation_level=None)
            try:
                marker.initialize(db)
                initialize_dispatch_claims(db)
                with AdvisoryAttemptStore(path / 'local-advisory.sqlite3') as store:
                    ticket = store.reserve(original, MODEL, now=NOW, approved=True, halted=False)['ticket']
                    marker.arm(db, ticket['reservation_id'])
                    before = store.status(original['plan_id'], halted=False)
                    states = iter((False, True))
                    with self.assertRaises(PermissionError):
                        claim_and_stage_generate(db, store, ticket, original, current,
                            'qwen3:14b', MODEL, now=now, approved=True,
                            halt_check=lambda: next(states))
                    receipt = inspect_armed_dispatch(db, ticket)
                    self.assertEqual(receipt['state'], 'CLAIM_RECORDED')
                    with self.assertRaises(PermissionError):
                        claim_and_stage_generate(db, store, ticket, original, current,
                            'qwen3:14b', MODEL, now=now, approved=True, halt_check=lambda: False)
                    self.assertEqual(inspect_armed_dispatch(db, ticket), receipt)
                    self.assertEqual(store.status(original['plan_id'], halted=False), before)
                    marker.require_armed(db, ticket['reservation_id'])
            finally:
                db.close()
