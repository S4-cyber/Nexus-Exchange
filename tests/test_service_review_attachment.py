import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from nexus_exchange.service_scenario_review import bind_reference, verify_review_attachment


def scenario():
    return dict(source_id='erate', fee_cents=[20000, 30000],
                cost_cents=[12000, 18000], upfront_cash_cents=[0, 5000],
                available_cash_cents=5000, payment_days=[14, 30])


def reference(data):
    return f'sha256:{hashlib.sha256(data).hexdigest()};bytes:{len(data)}'


class ServiceReviewAttachmentTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'synthetic.txt'
        self.path.write_bytes(b'fixture')
        self.raw = scenario()
        self.opportunity = reference(b'notice')
        self.ref = reference(b'fixture')
        self.bindings = [bind_reference(self.raw, opportunity_ref=self.opportunity,
                          field='demand', reference=self.ref, halted=False)]

    def verify(self, **changes):
        options = dict(opportunity_ref=self.opportunity, bindings=self.bindings,
                       field='demand', reference=self.ref, path=self.path, halted=False)
        return verify_review_attachment(self.raw, **(options | changes))

    def test_real_match_and_mismatch_no_authority(self):
        result = self.verify()
        self.assertEqual(result['status'], 'BYTE_MATCH')
        self.assertTrue(result['byte_match'])
        self.assertEqual(result['scope_sha256'], self.bindings[0].scope_sha256)
        self.assertEqual(result['field'], 'demand')
        self.assertEqual(result['opportunity_ref'], self.opportunity)
        self.assertNotIn(str(self.path), repr(result))
        for key in ('independently_verified', 'execution_eligible', 'external_authority'):
            self.assertIs(result[key], False)
        self.path.write_bytes(b'changed')
        result = self.verify()
        self.assertEqual(result['status'], 'BYTE_MISMATCH')
        self.assertFalse(result['byte_match'])

    def test_opportunity_artifact_is_separate(self):
        self.path.write_bytes(b'notice')
        result = self.verify(field='opportunity', reference=self.opportunity, bindings=[])
        self.assertTrue(result['byte_match'])
        self.assertEqual(result['field'], 'opportunity')
        with self.assertRaises(ValueError):
            self.verify(field='opportunity', reference=self.ref)

    def test_unbound_or_stale_selection_never_reads(self):
        with patch('nexus_exchange.service_scenario_review.verify_reference') as read:
            for changes in (dict(field='fee_cents'), dict(field='unknown'),
                            dict(reference=reference(b'other')), dict(bindings=[]),
                            dict(field=['demand'])):
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    self.verify(**changes)
            self.raw['fee_cents'] = [1, 2]
            with self.assertRaises(ValueError):
                self.verify()
            read.assert_not_called()

    def test_halt_during_read(self):
        checks = []
        def halt():
            checks.append(True)
            return len(checks) >= 4
        with self.assertRaises(PermissionError):
            self.verify(halt_check=halt)
        self.assertGreaterEqual(len(checks), 4)
        for halted in (None, True, 0):
            with self.subTest(halted=halted), self.assertRaises(PermissionError):
                self.verify(halted=halted)
        with self.assertRaises(PermissionError):
            self.verify(halt_check=lambda: None)

    def test_scope_drift_after_read_rejected(self):
        from nexus_exchange.evidence import verify_reference
        def change(*args, **kwargs):
            result = verify_reference(*args, **kwargs)
            self.bindings.clear()
            return result
        with patch('nexus_exchange.service_scenario_review.verify_reference', side_effect=change):
            with self.assertRaises(ValueError):
                self.verify()

    def test_missing_file_and_malformed_reference(self):
        self.path.unlink()
        with self.assertRaises(ValueError):
            self.verify()
        with self.assertRaises(ValueError):
            self.verify(reference='fake')
