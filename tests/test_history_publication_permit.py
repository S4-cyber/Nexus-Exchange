"""Owned history fixtures; only the OS cryptographic boundary is substituted."""
from datetime import timedelta
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from nexus_exchange.usaspending_history_vault import TransactionHistory
from test_usaspending_history import AWARD, NOW, page


class HistoryPublicationPermitTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.path = self.root / 'scout-usaspending-history.dpapi'
        self.halted = Event()
        self.halt_on_protect = False
        self.store = TransactionHistory(self.root, permit=self.permit)
        crypto = patch('nexus_exchange.account_vault._crypt', side_effect=self.protect)
        crypto.start()
        self.addCleanup(crypto.stop)

    def permit(self):
        if self.halted.is_set():
            raise PermissionError('local permit withdrawn')

    def protect(self, raw, encrypt):
        # Synthetic reversible encoding for owned fixtures only, not encryption.
        if encrypt:
            if self.halt_on_protect:
                self.halted.set()
            return b'fixture:' + raw
        self.assertTrue(raw.startswith(b'fixture:'))
        return raw[len(b'fixture:'):]

    def record(self, offset=0):
        return self.store.record([page()], award_id=AWARD,
                                 retrieved_at=NOW + timedelta(seconds=offset))

    def test_record_denial_during_protection_preserves_history(self):
        self.record()
        original = self.path.read_bytes()
        self.halt_on_protect = True
        with self.assertRaises(PermissionError):
            self.record(1)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_retention_denial_during_protection_preserves_history(self):
        self.record()
        self.record(1)
        original = self.path.read_bytes()
        before = (NOW + timedelta(days=1)).isoformat()
        plan = self.store.preview_retention(award_id=AWARD, before=before)
        self.halt_on_protect = True
        with self.assertRaises(PermissionError):
            self.store.apply_retention(award_id=AWARD, before=before,
                expected_plan_sha256=plan['plan_sha256'], confirmed=True)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_halt_after_replacement_withholds_result_without_claiming_rollback(self):
        self.record()
        original = self.path.read_bytes()
        replace = os.replace
        def publish_then_halt(source, target):
            replace(source, target)
            self.halted.set()
        with patch('nexus_exchange.account_vault.os.replace', side_effect=publish_then_halt):
            with self.assertRaises(PermissionError):
                self.record(1)
        self.assertNotEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.root.iterdir()), [self.path])
        self.halted.clear()
        self.assertEqual(len(self.store.read(award_id=AWARD)['observations']), 2)
