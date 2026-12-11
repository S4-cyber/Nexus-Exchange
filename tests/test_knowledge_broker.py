import unittest
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexus_exchange.knowledge_broker import run_knowledge_action
from nexus_exchange.shared_knowledge import KnowledgeVault
from test_shared_knowledge import fixture_protection

PLAN = 'a' * 64
OTHER = 'd' * 64
TASK = 'b' * 64
NOW = datetime(2026, 12, 3, tzinfo=timezone.utc)
EVIDENCE = b'owned synthetic task result'
DIGEST = sha256(EVIDENCE).hexdigest()
NOTE = 'Synthetic lesson: review output totals.'


class KnowledgeBrokerTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.vault = KnowledgeVault(self.temp.name)
        self.plan = PLAN
        self.halted = False
        self.scope_reads = 0
        protection = patch('nexus_exchange.account_vault._crypt', side_effect=fixture_protection)
        protection.start()
        self.addCleanup(protection.stop)

    def permit(self):
        if self.halted:
            raise PermissionError('fixture halted')

    def scope(self):
        self.scope_reads += 1
        return self.plan

    def action(self, action, *, role='operator', plan=PLAN, confirmed=True, **inputs):
        return run_knowledge_action(self.vault, action, plan, role=role,
            confirmed=confirmed, permit=self.permit, current_scope=self.scope,
            now=NOW, **inputs)

    def remember(self, **changes):
        args = dict(task_id=TASK, evidence_bytes=EVIDENCE, evidence_sha256=DIGEST,
                    outcome='success', note=NOTE)
        args.update(changes)
        return self.action('remember', **args)

    def test_owner_scoped_evidence_and_shared_candidate_recall(self):
        result = self.remember()
        self.assertEqual(result['state'], 'RECORDED_CANDIDATE')
        self.assertIs(result['independently_verified'], False)
        self.assertIs(result['external_authority'], False)
        self.assertIs(result['training_authorized'], False)
        for role in ('scout', 'council', 'operator'):
            recalled = self.action('recall', role=role)
            (lesson,) = recalled['lessons']
            self.assertEqual((lesson.lesson_id, lesson.scope, lesson.task_id,
                              lesson.note, lesson.evidence_sha256, lesson.origin),
                             (result['lesson_id'], PLAN, TASK, NOTE, DIGEST, 'operator'))
            self.assertIs(lesson.candidate_only, True)
        raw = (Path(self.temp.name) / 'shared-knowledge.dpapi').read_bytes()
        self.assertNotIn(EVIDENCE, raw)
        self.assertNotIn(NOTE.encode(), raw)
        self.assertEqual(len(list(Path(self.temp.name).iterdir())), 1)

    def test_decline_and_halt_precede_scope_or_file_access(self):
        for answer in (False, None, 1):
            with self.assertRaises(PermissionError):
                self.remember(confirmed=answer)
        self.halted = True
        with self.assertRaises(PermissionError):
            self.action('recall')
        self.assertEqual(self.scope_reads, 0)
        self.assertFalse(self.vault.path.exists())

    def test_invalid_actions_and_shape_rejected(self):
        for action, inputs in (('promote', {}), ('recall', {'note': NOTE}),
                               ('forget', {}), ('remember', {})):
            with self.subTest(action=action), self.assertRaises(ValueError):
                self.action(action, **inputs)
        with self.assertRaises(ValueError):
            self.remember(role='aegis')
        self.assertFalse(self.vault.path.exists())

    def test_unmatched_or_oversized_evidence_not_retained(self):
        for changes in (dict(evidence_sha256='c' * 64), dict(evidence_bytes=b''),
                        dict(evidence_bytes=bytearray(EVIDENCE)),
                        dict(evidence_bytes=b'x' * (16 * 1024**2 + 1))):
            with self.subTest(kind=type(changes.get('evidence_bytes'))), self.assertRaises(ValueError):
                self.remember(**changes)
        self.assertFalse(self.vault.path.exists())

    def test_other_plan_cannot_recall_or_delete(self):
        key = self.remember()['lesson_id']
        with self.assertRaises(PermissionError):
            self.action('recall', plan=OTHER)
        self.plan = OTHER
        self.assertEqual(self.action('recall', plan=OTHER)['lessons'], ())
        self.assertEqual(self.action('forget', plan=OTHER, lesson_id=key)['state'], 'ABSENT')
        self.plan = PLAN
        self.assertEqual(len(self.action('recall')['lessons']), 1)
        self.assertEqual(self.action('forget', lesson_id=key)['state'], 'FORGOTTEN')
        self.assertEqual(self.action('recall')['lessons'], ())

    def test_scope_change_during_encryption_denies_write(self):
        def encrypt_and_change(data, encrypt):
            if encrypt:
                self.plan = OTHER
            return fixture_protection(data, encrypt)
        with patch('nexus_exchange.account_vault._crypt', side_effect=encrypt_and_change):
            with self.assertRaises(PermissionError):
                self.remember()
        self.assertFalse(self.vault.path.exists())

    def test_scope_change_during_decryption_withholds_notes(self):
        self.remember()
        def decrypt_and_change(data, encrypt):
            if not encrypt:
                self.plan = OTHER
            return fixture_protection(data, encrypt)
        with patch('nexus_exchange.account_vault._crypt', side_effect=decrypt_and_change):
            with self.assertRaises(PermissionError):
                self.action('recall')
        self.plan = PLAN
        self.assertEqual(len(self.action('recall')['lessons']), 1)

    def test_scope_resolution_failure_is_fail_closed(self):
        self.remember()
        with patch.object(self, 'scope', side_effect=OSError('fixture failure')):
            with self.assertRaises(PermissionError):
                self.action('recall')
