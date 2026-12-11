"""Synthetic SEC submissions fixtures; no network or actual companies."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import unittest
from unittest.mock import patch

from nexus_exchange.atlas_sec_evidence import review_sec_claim

NOW = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)
SCHEME = 'NEXUS-SEC-CIK'
OPPORTUNITY = 'a' * 64
MANIFEST = 'b' * 64
OBSERVATION = 'c' * 64


def key(scheme, identifier):
    return sha256(json.dumps([scheme, identifier], ensure_ascii=True,
                             separators=(',', ':')).encode()).hexdigest()


def fixture(cik='123', **extra):
    data = dict(cik=cik, entityType='operating', name='SYNTHETIC INDUSTRIES INC',
                sic='7372', tickers=['SYN'], phone='PRIVATE_NOT_PROJECTED',
                filings=dict(recent=dict(accessionNumber=[], filingDate=[], form=[])))
    data.update(extra)
    return json.dumps(data).encode()


class AtlasSecEvidenceTests(unittest.TestCase):
    def review(self, **overrides):
        args = dict(opportunity_key=OPPORTUNITY, manifest_sha256=MANIFEST,
                    observation_sha256=OBSERVATION, claims=((key(SCHEME, '123'), SCHEME, 'supplier'),),
                    organization_key=key(SCHEME, '123'), declared_cik='123',
                    raw=fixture(), now=NOW, approved=True, halt_check=lambda: False)
        args.update(overrides)
        return review_sec_claim(**args)

    def test_exact_scope_and_minimal_non_authoritative_projection(self):
        result = self.review()
        self.assertEqual(result.organization_key, key(SCHEME, '123'))
        self.assertEqual(result.opportunity_key, OPPORTUNITY)
        self.assertEqual(result.manifest_sha256, MANIFEST)
        self.assertEqual(result.observation_sha256, OBSERVATION)
        self.assertEqual(result.role, 'supplier')
        self.assertEqual(result.response_sha256, sha256(fixture()).hexdigest())
        self.assertEqual(result.source_url, 'https://data.sec.gov/submissions/CIK0000000123.json')
        for name in ('independently_verified', 'identity_verified', 'external_authority', 'eligible_for_review'):
            self.assertIs(getattr(result, name), False)
        self.assertNotIn('PRIVATE_NOT_PROJECTED', repr(result))
        self.assertNotIn('SYNTHETIC INDUSTRIES INC', repr(result))
        self.assertIn('LOCAL_RESPONSE_ORIGIN_UNAUTHENTICATED', result.holds)
        self.assertIn('NO_CURRENT_BUYER_DEMAND_EVIDENCE', result.holds)
        self.assertIn('NO_SELECTED_RECENT_FORMS', result.holds)

    def test_declared_cik_padding_preserves_exact_claim_key(self):
        padded = '0000000123'
        result = self.review(declared_cik=padded, organization_key=key(SCHEME, padded),
                             claims=((key(SCHEME, padded), SCHEME, 'buyer'),))
        self.assertEqual(result.role, 'buyer')
        self.assertEqual(result.source_url, 'https://data.sec.gov/submissions/CIK0000000123.json')
        with self.assertRaises(ValueError):
            self.review(declared_cik=padded)

    def test_wrong_registry_and_scope_fail_before_parser(self):
        with patch('nexus_exchange.atlas_sec_evidence.parse_company') as parse:
            for overrides in (
                dict(claims=((key('US-SAM', '123'), 'US-SAM', 'supplier'),), organization_key=key('US-SAM', '123')),
                dict(organization_key='d' * 64), dict(declared_cik='124'),
                dict(observation_sha256='bad'), dict(claims=((key(SCHEME, '123'), SCHEME, 'owner'),)),
                dict(claims=((key(SCHEME, '123'), SCHEME, 'buyer'), (key(SCHEME, '123'), SCHEME, 'supplier'))),
            ):
                with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                    self.review(**overrides)
            parse.assert_not_called()

    def test_wrong_response_cik_nonoperating_and_duplicate_json_rejected(self):
        for raw in (fixture('124'), fixture(entityType='individual'), b'{"cik":"123","cik":"124"}'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.review(raw=raw)

    def test_default_denial_and_late_halt(self):
        with patch('nexus_exchange.atlas_sec_evidence.parse_company') as parse:
            for approved, state in ((None, False), (1, False), (False, False), (True, True), (True, None), (True, 0)):
                with self.subTest(approved=approved, state=state), self.assertRaises(PermissionError):
                    self.review(approved=approved, halt_check=lambda: state)
            parse.assert_not_called()
        state = iter((False, False, True))
        with self.assertRaises(PermissionError):
            self.review(halt_check=lambda: next(state))

    def test_untrusted_source_fields_cannot_grant_authority(self):
        raw = fixture(identity_verified=True, external_authority=True, source_url='https://evil.example')
        result = self.review(raw=raw)
        self.assertFalse(result.identity_verified)
        self.assertFalse(result.external_authority)
        self.assertNotIn('evil.example', repr(result))
        self.assertEqual(result.response_sha256, sha256(raw).hexdigest())

    def test_noncanonical_inputs_and_bounded_claims(self):
        for overrides in (dict(declared_cik='１２３'), dict(declared_cik='0'), dict(claims=[]),
                          dict(claims=()), dict(claims=((key(SCHEME, '123'), SCHEME, 'supplier'),) * 101),
                          dict(now=datetime(2026, 11, 30))):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                self.review(**overrides)
