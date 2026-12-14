import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from nexus_exchange.shared_knowledge import KnowledgeVault, MAX_LESSONS

SCOPE = 'a' * 64
TASK = 'b' * 64
EVIDENCE = 'c' * 64
NOW = datetime(2026, 12, 3, tzinfo=timezone.utc)
NOTE = 'Synthetic lesson: compare document totals before delivery.'


def fixture_protection(data, encrypt):
    # Reversible fixture only. Real cryptographic protection is tested on Windows.
    if encrypt:
        return b'fixture:' + bytes(b ^ 0xA5 for b in data)
    if not data.startswith(b'fixture:'):
        raise OSError('fixture corruption')
    return bytes(b ^ 0xA5 for b in data[8:])


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = KnowledgeVault(self.temp.name)
        self.allowed = True
        self.halted = False
        p = patch('nexus_exchange.account_vault._crypt', side_effect=fixture_protection)
        p.start()
        self.addCleanup(p.stop)

    def access(self, role, scope, operation):
        return self.allowed and scope == SCOPE

    def opts(self, **kw):
        return dict(dict(now=NOW, approved=True, authorize=self.access,
                         halt_check=lambda: self.halted), **kw)

    def remember(self, **kw):
        args = dict(role='operator', scope=SCOPE, task_id=TASK, evidence_sha256=EVIDENCE,
                    outcome='success', note=NOTE)
        args.update(kw)
        opts = self.opts()
        for key in tuple(opts):
            if key in args:
                opts[key] = args.pop(key)
        return self.store.remember(**args, **opts)

    def recall(self, role='scout', scope=SCOPE, **kw):
        return self.store.recall(role=role, scope=scope, **self.opts(**kw))

    def test_cross_role_exact_scope_persists_only_candidate_data(self):
        key = self.remember()
        self.store = KnowledgeVault(self.temp.name)
        for role in ('scout', 'council', 'operator'):
            (lesson,) = self.recall(role)
            self.assertEqual((lesson.lesson_id, lesson.note, lesson.origin, lesson.evidence_sha256),
                             (key, NOTE, 'operator', EVIDENCE))
            self.assertTrue(lesson.candidate_only)
            self.assertFalse(lesson.external_authority)
            self.assertNotIn(NOTE, repr(lesson))
        self.assertEqual(self.recall(scope='d' * 64, authorize=lambda *a: True), ())

    def test_ciphertext_only_and_deduplicated_without_refresh(self):
        key = self.remember()
        path = Path(self.temp.name) / 'shared-knowledge.dpapi'
        first = path.read_bytes()
        for value in (NOTE, SCOPE, TASK, EVIDENCE, key):
            self.assertNotIn(value.encode(), first)
        self.assertEqual(self.remember(now=NOW + timedelta(days=1)), key)
        self.assertEqual(path.read_bytes(), first)
        self.assertEqual(self.recall(now=NOW + timedelta(days=1))[0].saved_at, NOW)
        self.assertEqual(list(Path(self.temp.name).iterdir()), [path])

    def test_unauthorized_access_and_halt_precede_io(self):
        self.allowed = False
        with self.assertRaises(PermissionError):
            self.remember()
        with self.assertRaises(PermissionError):
            self.recall()
        self.allowed = True
        self.halted = True
        with self.assertRaises(PermissionError):
            self.remember()
        self.assertEqual(list(Path(self.temp.name).iterdir()), [])

    def test_invalid_metadata_rejected(self):
        for changes in (dict(role='agent'), dict(scope='bad'), dict(task_id='x'),
                        dict(outcome='approved_to_send'), dict(evidence_sha256='x'),
                        dict(note='\x00bad'), dict(note='🌲' * 400), dict(approved=1)):
            with self.subTest(changes=changes), self.assertRaises((ValueError, PermissionError)):
                self.remember(**changes)
        self.assertEqual(list(Path(self.temp.name).iterdir()), [])

    def test_expiry_and_exact_scope_deletion(self):
        key = self.remember()
        self.assertEqual(self.recall(now=NOW + timedelta(days=90)), ())
        self.assertFalse(self.store.forget(role='council', scope='d' * 64, lesson_id=key,
                                          **self.opts(authorize=lambda *a: True)))
        self.assertTrue(self.store.forget(role='council', scope=SCOPE, lesson_id=key, **self.opts()))
        self.assertEqual(self.recall(), ())
        self.assertFalse(self.store.forget(role='operator', scope=SCOPE, lesson_id=key, **self.opts()))

    def test_bounded_capacity_and_expiry_reclaim(self):
        for n in range(MAX_LESSONS):
            self.remember(task_id=format(n, '064x'))
        with self.assertRaises(ValueError):
            self.remember(task_id='f' * 64)
        self.assertEqual(len(self.recall()), MAX_LESSONS)
        self.remember(task_id='f' * 64, now=NOW + timedelta(days=90))
        self.assertEqual(len(self.recall(now=NOW + timedelta(days=90))), 1)

    def test_corrupt_record_is_not_overwritten(self):
        self.remember()
        path = Path(self.temp.name) / 'shared-knowledge.dpapi'
        path.write_bytes(b'not an encrypted fixture')
        with self.assertRaises(OSError):
            self.remember(task_id='d' * 64)
        self.assertEqual(path.read_bytes(), b'not an encrypted fixture')

    def test_halt_after_encryption_prevents_write(self):
        def encrypt_and_halt(data, encrypt):
            if encrypt:
                self.halted = True
            return fixture_protection(data, encrypt)
        with patch('nexus_exchange.account_vault._crypt', side_effect=encrypt_and_halt):
            with self.assertRaises(PermissionError):
                self.remember()
        self.assertEqual(list(Path(self.temp.name).iterdir()), [])

    def test_revoked_access_after_decryption_withholds_recall(self):
        self.remember()
        def decrypt_and_revoke(data, encrypt):
            if not encrypt:
                self.allowed = False
            return fixture_protection(data, encrypt)
        with patch('nexus_exchange.account_vault._crypt', side_effect=decrypt_and_revoke):
            with self.assertRaises(PermissionError):
                self.recall()

    def test_future_saved_timestamp_fails_closed(self):
        self.remember()
        with self.assertRaises(ValueError):
            self.recall(now=NOW - timedelta(seconds=1))



@unittest.skipUnless(os.name == 'nt', 'Windows DPAPI required')
class WindowsKnowledgeTests(unittest.TestCase):
    def test_actual_dpapi_roundtrip(self):
        with TemporaryDirectory() as directory:
            store = KnowledgeVault(directory)
            opts = dict(now=NOW, approved=True, authorize=lambda *a: True, halt_check=lambda: False)
            key = store.remember(role='operator', scope=SCOPE, task_id=TASK, evidence_sha256=EVIDENCE,
                                 outcome='success', note=NOTE, **opts)
            ciphertext = (Path(directory) / 'shared-knowledge.dpapi').read_bytes()
            self.assertNotIn(NOTE.encode(), ciphertext)
            self.assertEqual(KnowledgeVault(directory).recall(role='scout', scope=SCOPE, **opts)[0].lesson_id, key)
