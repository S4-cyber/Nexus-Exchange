"""Both SEC review paths must still be timely after the final archive recall."""
from datetime import timedelta
import unittest
from unittest.mock import patch, sentinel

from nexus_exchange.atlas_sec_provider import review_fetched_sec_evidence
from nexus_exchange.atlas_sec_selected import review_selected_sec_evidence
import test_atlas_sec_provider as fixture


class SecPublicationTests(unittest.TestCase):
    def review(self, kind, late):
        current = [fixture.NOW]
        count = [0]

        def recall(**kwargs):
            count[0] += 1
            if count[0] == 2:
                current[0] = late
            return fixture.RECEIPT

        args = dict(compiled_archive_path=sentinel.archive, selected_receipt=fixture.RECEIPT,
                    organization_key=fixture.KEY, declared_cik='123', approved=True,
                    halt_check=lambda: False, clock=lambda: current[0])
        with patch('nexus_exchange.atlas_sec_selected.review_claim_receipt', side_effect=recall) as recalled, \
                patch('nexus_exchange.sec_company._request', return_value=(200, fixture.RAW)) as request, \
                patch('nexus_exchange.atlas_sec_selected.read_selected_csv', return_value=fixture.RAW) as reader, \
                patch('nexus_exchange.atlas_sec_selected.review_sec_claim', return_value=sentinel.local):
            def perform():
                if kind == 'provider':
                    return review_fetched_sec_evidence(requester_organization=fixture.ORG,
                        requester_email=fixture.EMAIL, **args)
                return review_selected_sec_evidence(sentinel.file, **args)

            if late < fixture.NOW or late >= fixture.NOW + timedelta(days=30):
                error = ('ATLAS_SEC_CLOCK_REGRESSION' if late < fixture.NOW else
                         'ATLAS_SEC_RECEIPT_UNAVAILABLE_OR_CHANGED')
                with self.assertRaisesRegex(ValueError, error):
                    perform()
            elif kind == 'local':
                self.assertIs(perform(), sentinel.local)
            else:
                self.assertEqual(perform().retrieved_at, fixture.NOW)
            self.assertEqual(recalled.call_count, 2)
            if kind == 'provider':
                request.assert_called_once()
                reader.assert_not_called()
            else:
                reader.assert_called_once()
                request.assert_not_called()

    def test_late_expiry_or_regression_withholds_both_results(self):
        for kind in ('local', 'provider'):
            for late in (fixture.NOW + timedelta(days=30), fixture.NOW - timedelta(seconds=1)):
                with self.subTest(kind=kind, late=late):
                    self.review(kind, late)

    def test_late_but_fresh_completion_preserves_evidence_timestamp(self):
        for kind in ('local', 'provider'):
            with self.subTest(kind=kind):
                self.review(kind, fixture.NOW + timedelta(seconds=1))
