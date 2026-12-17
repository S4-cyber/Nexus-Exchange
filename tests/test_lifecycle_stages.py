import unittest
from nexus_exchange.operator_lifecycle import lifecycle_stages


class LifecycleStageTests(unittest.TestCase):
    def test_no_invoice_and_declared_acceptance(self):
        for note, expected in ((None, 'NO_LOCAL_CLAIM'),
                               ('acceptance_claim_noted', 'ACCEPTANCE_CLAIM_UNVERIFIED'),
                               ('revision_request_noted', 'REVISION_REQUEST_UNVERIFIED'),
                               ('rejection_claim_noted', 'REJECTION_CLAIM_UNVERIFIED')):
            with self.subTest(note=note):
                stages = lifecycle_stages(note, None, None, None)
                self.assertEqual(stages['acceptance'], expected)
                self.assertEqual(stages['collection'], 'NO_LOCAL_SIMULATION')
                self.assertEqual(stages['external_delivery'], 'NOT_AUTHORIZED_OR_VERIFIED')

    def test_model_dates_and_evidence_hold(self):
        for status, received, outstanding, expected in (
                ('SIM_NOT_YET_ISSUED', 0, 0, 'MODEL_NOT_YET_ISSUED'),
                ('SIM_NOT_DUE', 0, 200, 'MODEL_UNPAID'),
                ('SIM_OVERDUE', 50, 150, 'MODEL_PARTIAL'),
                ('SIM_SETTLED_AS_OF', 200, 0, 'MODEL_SETTLED')):
            with self.subTest(status=status):
                self.assertEqual(lifecycle_stages('acceptance_claim_noted', status,
                    received, outstanding)['collection'], expected)
                self.assertEqual(lifecycle_stages('revision_request_noted', status,
                    received, outstanding, evidence_changed=True)['collection'],
                    'HISTORICAL_MODEL_HELD')

    def test_rejects_inconsistent_and_noncanonical_inputs(self):
        for args in ((None, None, 0, 0), (None, 'SIM_NOT_DUE', 0, 10),
                     ('acceptance_claim_noted', 'SIM_SETTLED_AS_OF', 0, 0),
                     ('acceptance_claim_noted', 'SIM_NOT_DUE', True, 10),
                     ('acceptance_claim_noted', 'SIM_OVERDUE', 10, 0),
                     ('acceptance_claim_noted', 'unknown', 0, 10),
                     ('invalid', None, None, None)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                lifecycle_stages(*args)
        with self.assertRaises(ValueError):
            lifecycle_stages(None, None, None, None, evidence_changed=True)
        with self.assertRaises(ValueError):
            lifecycle_stages(None, None, None, None, evidence_changed=1)
