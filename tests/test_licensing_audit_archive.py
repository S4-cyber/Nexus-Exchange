"""Real SQLite integration for exact retained Scout archive checks."""
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from nexus_exchange.lead_store import LeadStore
from nexus_exchange.licensing import empty, stage_scout, declare_scout
from nexus_exchange.licensing_audit import audit_retained, prepare_retained_refresh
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
            with self.assertRaises(ValueError):
                prepare_retained_refresh(state, identifier, path, now=NOW, halt_check=lambda: False)
            proposal = dict(requirements=[dict(category='government', jurisdiction='us',
                                              qualification='synthetic-registration')],
                            source='https://example.invalid/requirements')
            state = declare_scout(state, identifier, selected, queue, proposal, 'b'*64, confirmed=True)
            self.assertIn('declaration', state['opportunities'][0])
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
            saved = deepcopy(state)
            refreshed = prepare_retained_refresh(state, identifier, path, now=later, halt_check=lambda: False)
            self.assertEqual(state, saved)
            self.assertEqual(path.read_bytes(), before)
            row = refreshed['opportunities'][0]
            self.assertEqual(row['id'], identifier)
            self.assertEqual(row['entity'], 'fixture-entity')
            self.assertEqual(row['scout']['observation_sha256'], changed['latest_observation_sha256'])
            self.assertEqual(row['state'], 'pending')
            self.assertIsNone(row['requirements'])
            self.assertNotIn('declaration', row)
            self.assertEqual(audit_retained(refreshed, identifier, path, now=later,
                                           halt_check=lambda: False)['status'], 'ARCHIVE_MATCH')
