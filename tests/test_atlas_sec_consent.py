"""Local consent preview uses exactly one archived claim; never grants approval."""
from dataclasses import replace, FrozenInstanceError
from datetime import datetime, timezone
from hashlib import sha256
import unittest
from unittest.mock import patch, sentinel

from nexus_exchange import atlas_sec_provider as provider
from nexus_exchange.organization_memory import ClaimReceipt

NOW = datetime(2026, 1, 2, tzinfo=timezone.utc)
KEY = sha256(b'["NEXUS-SEC-CIK","123"]').hexdigest()
RECEIPT = ClaimReceipt('a'*64, 'b'*64, 'c'*64, NOW, ((KEY, 'NEXUS-SEC-CIK', 'supplier'),))
ORG = 'Synthetic Review LLC'
EMAIL = 'review@example.test'


class SecConsentTests(unittest.TestCase):
    def preview(self, **overrides):
        args = dict(selected_receipt=RECEIPT, organization_key=KEY, declared_cik='123',
                    requester_organization=ORG, requester_email=EMAIL)
        args.update(overrides)
        return provider.prepare_sec_provider_consent(**args)

    def test_exact_scope_endpoint_and_header(self):
        with patch('nexus_exchange.atlas_sec_selected.review_claim_receipt') as recall, \
                patch.object(provider, 'fetch_company') as fetch:
            plan = self.preview()
            recall.assert_not_called()
            fetch.assert_not_called()
        self.assertEqual(plan.endpoint, 'https://data.sec.gov/submissions/CIK0000000123.json')
        self.assertEqual(plan.role, 'supplier')
        self.assertEqual(plan.declared_cik, '123')
        self.assertIs(plan.receipt, RECEIPT)
        for value in (RECEIPT.opportunity_key, RECEIPT.manifest_sha256, RECEIPT.observation_sha256,
                      KEY, plan.endpoint, 'NexusExchange-Preview/1 '+ORG+' '+EMAIL):
            self.assertIn(value, plan.confirmation_text())
        self.assertIn('does not authorize', plan.confirmation_text())
        self.assertNotIn(ORG, repr(plan))
        self.assertNotIn(EMAIL, repr(plan))
        with self.assertRaises(FrozenInstanceError):
            plan.declared_cik = '124'

    def test_original_spelling_and_ambiguous_scope_rejected(self):
        for kwargs in (dict(declared_cik='0000000123'), dict(organization_key='d'*64),
                       dict(selected_receipt=None), dict(selected_receipt=replace(RECEIPT,
                           claims=RECEIPT.claims*2)), dict(selected_receipt=replace(RECEIPT,
                           manifest_sha256='invalid'))):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.preview(**kwargs)

    def test_header_validation_and_buyer_role(self):
        for kwargs in (dict(requester_email='bad'), dict(requester_organization='A\nB'),
                       dict(requester_email='x@example.test\r\nX: y')):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.preview(**kwargs)
        plan = self.preview(selected_receipt=replace(RECEIPT, claims=((KEY, 'NEXUS-SEC-CIK', 'buyer'),)))
        self.assertEqual(plan.role, 'buyer')

    def test_preview_never_substitutes_for_actual_approval(self):
        self.preview()
        with patch.object(provider, 'fetch_company') as fetch:
            with self.assertRaises(PermissionError):
                provider.review_fetched_sec_evidence(compiled_archive_path=sentinel.archive,
                    selected_receipt=RECEIPT, organization_key=KEY, declared_cik='123',
                    requester_organization=ORG, requester_email=EMAIL,
                    approved=None, halt_check=lambda: False, clock=lambda: NOW)
            fetch.assert_not_called()

    def test_backend_uses_exact_prepared_values_and_keeps_holds(self):
        stamp = NOW.isoformat()
        report = dict(format='nexus-atlas-sec-company-v1', classification='PUBLIC_FILER_METADATA_ONLY',
            entity_type='operating', cik='0000000123', source_url='https://data.sec.gov/submissions/CIK0000000123.json',
            research_only=True, requests=1, transport='HTTPS_PUBLIC_METADATA_REQUEST', raw_sha256='d'*64,
            reasons=sorted(provider._REQUIRED_HOLDS), retrieved_at=stamp, evaluated_at=stamp)
        report.update({flag: False for flag in provider._DENIAL_FLAGS})
        with patch('nexus_exchange.atlas_sec_selected.review_claim_receipt', return_value=RECEIPT) as recall, \
                patch.object(provider, 'fetch_company', return_value=report) as fetch, \
                patch.object(provider, 'prepare_sec_provider_consent', wraps=provider.prepare_sec_provider_consent) as prepare:
            result = provider.review_fetched_sec_evidence(compiled_archive_path=sentinel.archive,
                selected_receipt=RECEIPT, organization_key=KEY, declared_cik='123',
                requester_organization=ORG, requester_email=EMAIL, approved=True,
                halt_check=lambda: False, clock=lambda: NOW)
            prepare.assert_called_once()
            fetch.assert_called_once()
            self.assertEqual(fetch.call_args.args, ('123', ORG, EMAIL))
            self.assertEqual(recall.call_count, 2)
        self.assertFalse(result.external_authority)
        self.assertIn('PROVIDER_RESPONSE_NOT_INDEPENDENTLY_AUTHENTICATED', result.holds)
        self.assertNotIn(EMAIL, repr(result))
