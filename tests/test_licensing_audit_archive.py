"""Real SQLite integration for exact retained Scout archive checks."""
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from nexus_exchange.lead_store import LeadStore
from nexus_exchange.licensing import empty, stage_scout
from nexus_exchange.licensing_audit import audit_retained
from nexus_exchange.licensing_scout import read_queue
from test_lead_store import NOW, reports


class ExactAuditArchiveTests(unittest.TestCase):
    def test_real_exact_lookup_and_drift_never_write(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'scout-leads.sqlite3'
            report = reports()[0]
            with LeadStore(path) as store:
                store.record(report, now=NOW, halted=False)
            queue = read_queue(path, now=NOW, halt_check=lambda: False)
            selected = queue['candidates'][0]
            state = stage_scout(empty(), selected, queue, 'fixture-entity', confirmed=True)
            identifier = state['opportunities'][0]['id']
            before = path.read_bytes()
            match = audit_retained(state, identifier, path, now=NOW, halt_check=lambda: False)
            self.assertEqual(match['status'], 'ARCHIVE_MATCH')
            self.assertEqual(match['latest_observation_sha256'], selected['observation_sha256'])
            self.assertEqual(path.read_bytes(), before)
            newer = deepcopy(report)
            later = NOW + timedelta(minutes=1)
            newer['leads'][0]['retrieved_at'] = later.isoformat()
            newer['leads'][0]['title'] = 'Updated synthetic licensing lead'
            with LeadStore(path) as store:
                store.record(newer, now=later, halted=False)
            before = path.read_bytes()
            changed = audit_retained(state, identifier, path, now=later, halt_check=lambda: False)
            self.assertEqual(changed['status'], 'ARCHIVE_CHANGED')
            self.assertNotEqual(changed['latest_observation_sha256'], selected['observation_sha256'])
            self.assertEqual(path.read_bytes(), before)
            self.assertIs(changed['external_authority'], False)
