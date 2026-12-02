"""Selected receipt/file boundary; synthetic fixtures only."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import unittest
from unittest.mock import patch, sentinel

from nexus_exchange.atlas_sec_selected import review_selected_sec_evidence
from nexus_exchange.organization_memory import ClaimReceipt

NOW = datetime(2026, 1, 2, tzinfo=timezone.utc)
KEY = sha256(b'["NEXUS-SEC-CIK","123"]').hexdigest()
RECEIPT = ClaimReceipt('a' * 64, 'b' * 64, 'c' * 64, NOW,
                       ((KEY, 'NEXUS-SEC-CIK', 'supplier'),))
MODULE = 'nexus_exchange.atlas_sec_selected.'


class SelectedSecBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.recall = self.start_patch('review_claim_receipt', RECEIPT)
        self.reader = self.start_patch('read_selected_csv', b'{}')
        self.compare = self.start_patch('review_sec_claim', sentinel.review)

    def start_patch(self, name, value):
        p = patch(MODULE + name, return_value=value)
        self.addCleanup(p.stop)
        return p.start()

    def review(self, **overrides):
        inputs = dict(compiled_archive_path=sentinel.archive, selected_receipt=RECEIPT,
                      organization_key=KEY, declared_cik='123', approved=True,
                      halt_check=lambda: False, clock=lambda: NOW)
        inputs.update(overrides)
        return review_selected_sec_evidence(sentinel.file, **inputs)

    def test_exact_pins_and_fresh_recall_on_both_sides(self):
        self.assertIs(self.review(), sentinel.review)
        self.assertEqual(self.recall.call_count, 2)
        for call in self.recall.call_args_list:
            self.assertEqual(call.kwargs['opportunity_key'], RECEIPT.opportunity_key)
            self.assertEqual(call.kwargs['manifest_sha256'], RECEIPT.manifest_sha256)
            self.assertIs(call.kwargs['approved'], True)
        self.reader.assert_called_once()
        self.assertIs(self.reader.call_args.args[0], sentinel.file)
        self.assertEqual(self.reader.call_args.kwargs['source_format'], 'UTF8_JSON_RECORDS')
        self.assertEqual(self.compare.call_args.kwargs['observation_sha256'], RECEIPT.observation_sha256)
        self.assertEqual(self.compare.call_args.kwargs['claims'], RECEIPT.claims)
        self.assertEqual(self.compare.call_args.kwargs['raw'], b'{}')

    def test_denied_state_never_reads_anything(self):
        for approved, halted in ((None, False), (1, False), (False, False), (True, None), (True, True), (True, 0)):
            with self.subTest(approved=approved, halted=halted), self.assertRaises(PermissionError):
                self.review(approved=approved, halt_check=lambda: halted)
        self.recall.assert_not_called()
        self.reader.assert_not_called()
        self.compare.assert_not_called()

    def test_bad_selection_and_missing_receipt_do_not_read_file(self):
        for overrides in (dict(selected_receipt=None), dict(organization_key='d' * 64),
                          dict(compiled_archive_path=None), dict(declared_cik='124'),
                          dict(declared_cik='0000000123')):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                self.review(**overrides)
        self.recall.assert_not_called()
        for current in (None, replace(RECEIPT, observation_sha256='d' * 64),
                        replace(RECEIPT, captured_at=NOW + timedelta(seconds=1))):
            self.recall.return_value = current
            with self.assertRaises(ValueError):
                self.review()
        self.reader.assert_not_called()
        self.compare.assert_not_called()

    def test_revoked_or_changed_after_comparison_withholds_result(self):
        for current in (None, replace(RECEIPT, claims=()),
                        replace(RECEIPT, observation_sha256='d' * 64)):
            self.recall.side_effect = [RECEIPT, current]
            with self.assertRaises(ValueError):
                self.review()
        self.assertEqual(self.compare.call_count, 3)

    def test_halt_during_file_read_or_final_recall_withholds(self):
        state = [False]
        def read(*args, **kwargs):
            state[0] = True
            return b'{}'
        self.reader.side_effect = read
        with self.assertRaises(PermissionError):
            self.review(halt_check=lambda: state[0])
        self.compare.assert_not_called()
        state[0] = False
        self.reader.side_effect = None
        def recall(**kwargs):
            if self.recall.call_count == 3:
                state[0] = True
            return RECEIPT
        self.recall.side_effect = recall
        with self.assertRaises(PermissionError):
            self.review(halt_check=lambda: state[0])

    def test_clock_regression_and_expiry_during_review(self):
        for finish in (NOW - timedelta(seconds=1), NOW + timedelta(days=30)):
            with self.subTest(finish=finish), self.assertRaises(ValueError):
                self.review(clock=iter((NOW, finish)).__next__)
