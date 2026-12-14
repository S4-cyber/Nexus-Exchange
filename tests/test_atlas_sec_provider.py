"""Archive-bound public SEC lookup contract; all provider calls are synthetic."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import unittest
from unittest.mock import patch, sentinel

from nexus_exchange.atlas_sec_provider import review_fetched_sec_evidence
from nexus_exchange.organization_memory import ClaimReceipt
from nexus_exchange.sec_company import SecError

NOW = datetime(2026, 1, 2, tzinfo=timezone.utc)
KEY = sha256(b'["NEXUS-SEC-CIK","123"]').hexdigest()
RECEIPT = ClaimReceipt('a' * 64, 'b' * 64, 'c' * 64, NOW,
                       ((KEY, 'NEXUS-SEC-CIK', 'supplier'),))
ORG = 'Synthetic Review LLC'
EMAIL = 'review@example.test'
RAW = json.dumps(dict(cik='123', entityType='operating', name='Synthetic Filer',
                      phone='PRIVATE_NOT_PROJECTED',
                      filings=dict(recent=dict(accessionNumber=[], filingDate=[], form=[])))).encode()


class SecProviderTests(unittest.TestCase):
    def setUp(self):
        recall = patch('nexus_exchange.atlas_sec_selected.review_claim_receipt', return_value=RECEIPT)
        request = patch('nexus_exchange.sec_company._request', return_value=(200, RAW))
        self.recall = recall.start()
        self.request = request.start()
        self.addCleanup(recall.stop)
        self.addCleanup(request.stop)

    def review(self, **overrides):
        args = dict(compiled_archive_path=sentinel.archive, selected_receipt=RECEIPT,
                    organization_key=KEY, declared_cik='123', requester_organization=ORG,
                    requester_email=EMAIL, approved=True, halt_check=lambda: False,
                    clock=lambda: NOW)
        args.update(overrides)
        return review_fetched_sec_evidence(**args)

    def test_scoped_single_request_minimal_report(self):
        result = self.review()
        self.request.assert_called_once_with('0000000123', 'NexusExchange-Preview/1 ' + ORG + ' ' + EMAIL)
        self.assertEqual(self.recall.call_count, 2)
        self.assertEqual(result.opportunity_key, RECEIPT.opportunity_key)
        self.assertEqual(result.manifest_sha256, RECEIPT.manifest_sha256)
        self.assertEqual(result.observation_sha256, RECEIPT.observation_sha256)
        self.assertEqual(result.organization_key, KEY)
        self.assertEqual(result.role, 'supplier')
        self.assertEqual(result.response_sha256, sha256(RAW).hexdigest())
        self.assertEqual(result.source_url, 'https://data.sec.gov/submissions/CIK0000000123.json')
        self.assertEqual(result.retrieved_at, NOW)
        self.assertEqual(result.requests, 1)
        for flag in ('authenticated_origin', 'independently_verified', 'identity_verified',
                     'external_authority', 'eligible_for_review', 'contact_permission'):
            self.assertIs(getattr(result, flag), False)
        self.assertIn('INDEPENDENT_IDENTITY_REVIEW_REQUIRED', result.holds)
        self.assertIn('PROVIDER_RESPONSE_NOT_INDEPENDENTLY_AUTHENTICATED', result.holds)
        self.assertIn('ARCHIVED_SCOPE_REVALIDATION_REQUIRED', result.holds)
        for private in (ORG, EMAIL, 'Synthetic Filer', 'PRIVATE_NOT_PROJECTED'):
            self.assertNotIn(private, repr(result))

    def test_denied_or_invalid_scope_never_requests(self):
        for args in (dict(approved=None), dict(approved=1), dict(halt_check=lambda: None),
                     dict(halt_check=lambda: True), dict(halt_check=lambda: 0)):
            with self.subTest(args=args), self.assertRaises(PermissionError):
                self.review(**args)
        for args in (dict(declared_cik='124'), dict(declared_cik='0000000123'),
                     dict(organization_key='d' * 64), dict(selected_receipt=None),
                     dict(compiled_archive_path=None), dict(requester_email='invalid')):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.review(**args)
        self.request.assert_not_called()

    def test_missing_superseded_or_expired_receipt_prevents_lookup(self):
        for current in (None, replace(RECEIPT, claims=()),
                        replace(RECEIPT, observation_sha256='d' * 64)):
            self.recall.return_value = current
            with self.subTest(current=current), self.assertRaises(ValueError):
                self.review()
        self.recall.return_value = RECEIPT
        with self.assertRaises(ValueError):
            self.review(clock=lambda: NOW + timedelta(days=30))
        self.request.assert_not_called()

    def test_archive_change_or_revocation_after_response_withholds_result(self):
        for current in (None, replace(RECEIPT, claims=()),
                        replace(RECEIPT, captured_at=NOW + timedelta(seconds=1))):
            self.recall.side_effect = (RECEIPT, current)
            with self.subTest(current=current), self.assertRaises(ValueError):
                self.review()
        self.assertEqual(self.request.call_count, 3)

    def test_halt_during_response_and_no_retry_on_provider_failure(self):
        state = [False]
        def response(*args):
            state[0] = True
            return 200, RAW
        self.request.side_effect = response
        with self.assertRaises(PermissionError):
            self.review(halt_check=lambda: state[0])
        self.request.assert_called_once()
        self.request.reset_mock(side_effect=True)
        self.request.return_value = (429, b'')
        with self.assertRaisesRegex(SecError, 'SEC_ACCESS_OR_RATE_LIMIT_STOP'):
            self.review()
        self.request.assert_called_once()

    def test_clock_regression_or_expiry_after_provider_read(self):
        for finish in (NOW - timedelta(seconds=1), NOW + timedelta(days=30)):
            # Bound review start, adapter start, adapter response, bound review finish.
            clock = iter((NOW, NOW, NOW, finish)).__next__
            with self.subTest(finish=finish), self.assertRaises(ValueError):
                self.review(clock=clock)
        self.assertEqual(self.request.call_count, 2)

    def test_expiry_or_clock_regression_before_transmission(self):
        for second in (NOW + timedelta(days=30), NOW - timedelta(seconds=1)):
            with self.subTest(second=second), self.assertRaises(ValueError):
                self.review(clock=iter((NOW, second)).__next__)
        self.request.assert_not_called()

    def test_ambiguous_claim_scope_rejected_before_request(self):
        for claims in (RECEIPT.claims * 2, RECEIPT.claims + ((KEY, 'NEXUS-SEC-CIK', 'buyer'),)):
            receipt = replace(RECEIPT, claims=claims)
            self.recall.return_value = receipt
            with self.subTest(claims=claims), self.assertRaises(ValueError):
                self.review(selected_receipt=receipt)
        self.request.assert_not_called()

    def test_inconsistent_adapter_report_is_rejected(self):
        from nexus_exchange.sec_company import fetch_company
        report = fetch_company('123', ORG, EMAIL, approved=True,
                               halt_check=lambda: False, clock=lambda: NOW)
        self.request.reset_mock()
        for changes in (dict(requests=True), dict(cik='0000000124'),
                        dict(external_authority=True), dict(authenticated_origin=True),
                        dict(source_url='https://example.org'), dict(reasons=[]),
                        dict(raw_sha256='bad'), dict(retrieved_at='2026-01-01T00:00:00+00:00')):
            with self.subTest(changes=changes), patch(
                    'nexus_exchange.atlas_sec_provider.fetch_company', return_value=dict(report, **changes)):
                with self.assertRaises(ValueError):
                    self.review()
        self.request.assert_not_called()

    def test_untrusted_provider_fields_cannot_override_scope_or_authority(self):
        value = json.loads(RAW)
        value.update(external_authority=True, independently_verified=True,
                     source_url='https://example.org/not-sec', contact_permission=True)
        raw = json.dumps(value).encode()
        self.request.return_value = (200, raw)
        result = self.review()
        self.assertEqual(result.response_sha256, sha256(raw).hexdigest())
        self.assertFalse(result.external_authority)
        self.assertFalse(result.contact_permission)
        self.assertNotIn('not-sec', repr(result))
        self.request.return_value = (200, json.dumps(dict(value, cik='124')).encode())
        with self.assertRaises(SecError):
            self.review()
