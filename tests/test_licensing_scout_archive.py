"""Exercise the real local archive bridge using owned provider fixtures."""
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from nexus_exchange.lead_store import LeadStore
from nexus_exchange.licensing_scout import read_queue
from test_lead_store import NOW, reports


class LicensingScoutArchiveTests(unittest.TestCase):
    def test_real_archive_read_and_observation_drift(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'scout-leads.sqlite3'
            report = reports()[0]
            with LeadStore(path) as store:
                store.record(report, now=NOW, halted=False)
                original = store.browse(now=NOW, halted=False)['leads'][0]
            before = path.read_bytes()
            first = read_queue(path, now=NOW, halt_check=lambda: False)['candidates'][0]
            self.assertEqual(first['observation_sha256'], original['observation_sha256'])
            self.assertEqual(first['key'], original['key'])
            self.assertEqual(first['blockers'], original['blockers'])
            self.assertEqual(path.read_bytes(), before)
            newer = deepcopy(report)
            later = NOW + timedelta(minutes=1)
            newer['leads'][0]['retrieved_at'] = later.isoformat()
            newer['leads'][0]['title'] = 'Updated synthetic licensing lead'
            with LeadStore(path) as store:
                store.record(newer, now=later, halted=False)
            latest = read_queue(path, now=later, halt_check=lambda: False)['candidates'][0]
            self.assertEqual(latest['key'], first['key'])
            self.assertNotEqual(latest['observation_sha256'], first['observation_sha256'])
            self.assertIsNone(latest['requirements'])
            self.assertFalse(latest['external_authority'])

    def test_missing_archive_never_created(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'missing.sqlite3'
            with self.assertRaises(ValueError):
                read_queue(path, now=NOW, halt_check=lambda: False)
            self.assertFalse(path.exists())
