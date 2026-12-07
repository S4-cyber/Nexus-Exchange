import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from nexus_exchange.advisory_attempts import AdvisoryAttemptStore
from nexus_exchange.ollama_reserved import prepare_reserved_generate
from test_context_packet import NOW, snapshot
from test_advisory_current_scope_integration import refresh
from test_local_advisory_integration import MODEL


class ReservedGenerateIntegrationTests(unittest.TestCase):
    def test_reserved_bytes_and_stale_ticket(self):
        original = snapshot(held=True, reference=True)
        current = refresh(original)
        now = NOW + timedelta(microseconds=100)
        with tempfile.TemporaryDirectory() as root:
            with AdvisoryAttemptStore(Path(root) / 'local-advisory.sqlite3') as store:
                reservation = store.reserve(original, MODEL, now=NOW, approved=True, halted=False)
                ticket = reservation['ticket']
                before = store.status(original['plan_id'], halted=False)

                def prepare(fresh=current, model_pin=MODEL, **changes):
                    opts = dict(now=now, approved=True, halted=False)
                    return prepare_reserved_generate(store, ticket, original, fresh,
                        'qwen3:14b', model_pin, **dict(opts, **changes))

                request, raw = prepare()
                self.assertEqual(request, reservation['request'])
                self.assertEqual(json.loads(json.loads(raw)['prompt'].split('\n', 1)[1]), request)
                self.assertEqual(prepare(), (request, raw))
                for flag in ('independently_verified', 'execution_eligible', 'external_authority', 'dispatch_enabled'):
                    self.assertIs(request[flag], False)
                with self.assertRaises(ValueError):
                    prepare(fresh=refresh(snapshot()))
                with self.assertRaises(ValueError):
                    prepare(model_pin='e'*64)
                with self.assertRaises(ValueError):
                    prepare(now=NOW + timedelta(minutes=6))
                with self.assertRaises(PermissionError):
                    prepare(halted=True)
                with self.assertRaises(ValueError):
                    prepare(current_history_pin={})
                self.assertEqual(store.status(original['plan_id'], halted=False), before)
                store.fail(ticket, 'TIMEOUT', now=now, approved=True, halted=False, worker_drained=True)
                with self.assertRaises(ValueError):
                    prepare()
