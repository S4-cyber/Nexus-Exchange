"""Real saved-plan/runtime integration using owned synthetic evidence."""
from hashlib import sha256
import unittest
from unittest.mock import patch

from nexus_exchange.owner_profile import ProfileStore
from nexus_exchange.runtime_guard import RuntimeGuard
from test_owner_profile import profile
import test_scenario_council as council_fixture
from test_shared_knowledge import fixture_protection


class RuntimeKnowledgeTests(unittest.TestCase):
    def setUp(self):
        fixture = council_fixture.ScenarioCouncilTests('test_inspection_is_not_an_attempt')
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.fixture = fixture
        self.guard = RuntimeGuard(fixture.directory, clock=lambda: fixture.now)
        self.addCleanup(self.guard.close)
        protection = patch('nexus_exchange.account_vault._crypt', side_effect=fixture_protection)
        protection.start()
        self.addCleanup(protection.stop)
        self.path = fixture.directory / 'shared-knowledge.dpapi'

    def action(self, action, *, role='operator', confirmed=True, **inputs):
        return self.guard.knowledge_action(action, self.fixture.key, role=role,
                                            confirmed=confirmed, **inputs)

    def remember(self):
        evidence = self.fixture.evidence.read_bytes()
        return self.action('remember', task_id='a'*64, evidence_bytes=evidence,
            evidence_sha256=sha256(evidence).hexdigest(), outcome='partial',
            note='Synthetic review: collect missing evidence.')

    def test_owner_and_halt_gate_then_cross_role_recall(self):
        with self.assertRaises(PermissionError):
            self.action('recall')
        self.guard.resume()
        for answer in (None, False, 1):
            with self.assertRaises(PermissionError):
                self.action('recall', confirmed=answer)
        self.assertFalse(self.path.exists())
        before = self.fixture.path.read_bytes()
        receipt = self.remember()
        self.assertEqual(receipt['state'], 'RECORDED_CANDIDATE')
        for role in ('scout', 'council', 'operator'):
            (lesson,) = self.action('recall', role=role)['lessons']
            self.assertEqual(lesson.lesson_id, receipt['lesson_id'])
            self.assertEqual(lesson.scope, self.fixture.key)
            self.assertTrue(lesson.candidate_only)
        self.assertEqual(self.action('forget', role='council',
                         lesson_id=receipt['lesson_id'])['state'], 'FORGOTTEN')
        self.assertEqual(self.action('recall')['lessons'], ())
        self.assertEqual(self.fixture.path.read_bytes(), before)
        self.assertFalse((self.fixture.directory/'council.sqlite3').exists())
        self.assertFalse(self.guard._operator_active)

    def test_profile_drift_withholds_memory_and_releases_runtime(self):
        self.guard.resume()
        self.remember()
        ciphertext = self.path.read_bytes()
        with ProfileStore(self.fixture.directory/'owner-profile.sqlite3') as store:
            store.save(profile(hours_per_week=30), halted=False)
        with self.assertRaises(PermissionError):
            self.action('recall')
        self.assertEqual(self.path.read_bytes(), ciphertext)
        self.assertFalse(self.guard._operator_active)
