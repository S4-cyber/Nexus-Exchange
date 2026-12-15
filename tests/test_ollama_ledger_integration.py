import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from nexus_exchange.advisory_attempts import AdvisoryAttemptStore
from nexus_exchange.ollama_ledger import complete_captured_current
from test_context_packet import NOW, snapshot
from test_advisory_current_scope_integration import refresh
from test_local_advisory_integration import MODEL, wire
from test_ollama_advisory_integration import captured, inventory


class CapturedLedgerIntegrationTests(unittest.TestCase):
    def test_fresh_scope_reservation_and_no_replay(self):
        original = snapshot(held=True, reference=True)
        current = refresh(original)
        changed = refresh(snapshot())
        now = NOW + timedelta(microseconds=100)
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'local-advisory.sqlite3'
            with AdvisoryAttemptStore(path) as store:
                reserved = store.reserve(original, MODEL, now=NOW, approved=True, halted=False)
                request, ticket = reserved['request'], reserved['ticket']
                field = request['fields'][0]
                inner = wire(request, [dict(field=field['field'], reason=field['state'],
                                           reference_id=field['reference_ids'][0])])
                raw = captured(inner)
                opts = dict(expected_model='qwen3:14b', expected_model_sha256=MODEL,
                            inventory_before=inventory(), inventory_after=inventory(), now=now,
                            approved=True, halted=False, worker_drained=True)

                def complete(fresh=current, **changes):
                    return complete_captured_current(store, ticket, request, original,
                                                     fresh, raw, **dict(opts, **changes))

                for kwargs in (dict(fresh=changed), dict(inventory_after=inventory('e'*64))):
                    with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                        complete(**kwargs)
                    self.assertEqual(store.status(original['plan_id'], halted=False)['state'], 'RESERVED')
                with self.assertRaises(PermissionError):
                    complete(worker_drained=False)
                result = complete()
                self.assertEqual(result['state'], 'REVIEWED')
                review = result['review']
                self.assertEqual(review['source_hold'], 'SOURCE_REVIEW_REQUIRED')
                self.assertEqual(review['current_snapshot_sha256'], current['snapshot_sha256'])
                for flag in ('independently_verified', 'execution_eligible', 'external_authority', 'dispatch_enabled'):
                    self.assertIs(review[flag], False)
                with self.assertRaises(ValueError):
                    complete()
            with AdvisoryAttemptStore(path, existing_only=True) as store:
                self.assertEqual(store.status(original['plan_id'], halted=False)['state'], 'REVIEWED')
