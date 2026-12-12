import sqlite3
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from nexus_exchange import advisory_launch_marker as marker
from nexus_exchange.advisory_attempts import AdvisoryAttemptStore
from nexus_exchange.ollama_armed import (claim_armed_generate,
    initialize_dispatch_claims, inspect_armed_dispatch)
from nexus_exchange.ollama_ledger import complete_claimed_current
from test_advisory_current_scope_integration import refresh
from test_context_packet import NOW, snapshot
from test_local_advisory_integration import MODEL, wire
from test_ollama_advisory_integration import captured, inventory


class ClaimedCompletionIntegrationTests(unittest.TestCase):
    def test_real_claim_council_scope_wire_and_ledger(self):
        original = snapshot(held=True, reference=True)
        current = refresh(original)
        changed = refresh(snapshot())
        now = NOW + timedelta(microseconds=100)
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)
            db = sqlite3.connect(path / 'events.sqlite3', isolation_level=None)
            try:
                marker.initialize(db)
                initialize_dispatch_claims(db)
                with AdvisoryAttemptStore(path / 'local-advisory.sqlite3') as store:
                    reserved = store.reserve(original, MODEL, now=NOW, approved=True, halted=False)
                    ticket, request = reserved['ticket'], reserved['request']
                    marker.arm(db, ticket['reservation_id'])
                    field = request['fields'][0]
                    raw = captured(wire(request, [dict(field=field['field'],
                        reason=field['state'], reference_id=field['reference_ids'][0])]))
                    options = dict(expected_model='qwen3:14b', expected_model_sha256=MODEL,
                        inventory_before=inventory(), inventory_after=inventory(), now=now,
                        approved=True, halted=False, worker_drained=True)

                    def complete(fresh=current, **changes):
                        return complete_claimed_current(db, store, ticket, original, fresh,
                                                       raw, **dict(options, **changes))

                    with self.assertRaises(PermissionError):
                        complete()
                    self.assertEqual(store.status(original['plan_id'], halted=False)['state'], 'RESERVED')
                    claim_armed_generate(db, store, ticket, original, current, 'qwen3:14b',
                                         MODEL, now=now, approved=True, halted=False)
                    receipt = inspect_armed_dispatch(db, ticket)
                    for changes in (dict(fresh=changed), dict(expected_model='qwen3:4b'),
                                    dict(inventory_after=inventory('e'*64))):
                        with self.subTest(changes=changes), self.assertRaises(ValueError):
                            complete(**changes)
                        self.assertEqual(store.status(original['plan_id'], halted=False)['state'], 'RESERVED')
                    with self.assertRaises(PermissionError):
                        complete(worker_drained=False)
                    self.assertEqual(inspect_armed_dispatch(db, ticket), receipt)
                    result = complete()
                    self.assertEqual(result['state'], 'REVIEWED')
                    review = result['review']
                    self.assertEqual(review['source_hold'], 'SOURCE_REVIEW_REQUIRED')
                    self.assertEqual(review['current_snapshot_sha256'], current['snapshot_sha256'])
                    for flag in ('independently_verified', 'execution_eligible',
                                 'external_authority', 'dispatch_enabled'):
                        self.assertIs(review[flag], False)
                    with self.assertRaises(ValueError):
                        complete()
                    self.assertEqual(inspect_armed_dispatch(db, ticket), receipt)
            finally:
                db.close()
