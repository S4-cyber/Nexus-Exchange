import json
import unittest
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from nexus_exchange.sam_registration_response import inspect_response

NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)
UEI = 'ABCDEF123456'


def envelope():
    return {'totalRecords': 1, 'entityData': [{'entityRegistration': dict(
        ueiSAM=UEI, samRegistered='Yes', registrationStatus='Active',
        publicDisplayFlag='Y', exclusionStatusFlag='N', ueiStatus='Active',
        purposeOfRegistrationCode='Z2', registrationExpirationDate='2027-01-01',
        activationDate='2026-01-01', legalBusinessName='Synthetic name')}],
        'links': {'selfLink': 'https://api.sam.gov/entity-information/v3/entities?synthetic=1'}}


class ResponseTests(unittest.TestCase):
    def check(self, obj=None, raw=None, **kwargs):
        args = dict(expected_uei=UEI, observed_at=NOW, now=NOW, halted=False)
        args.update(kwargs)
        return inspect_response(json.dumps(envelope() if obj is None else obj).encode()
                                if raw is None else raw, **args)

    def test_exact_envelope_redacted_and_digest_bound(self):
        raw = json.dumps(envelope()).encode()
        result = self.check(raw=raw)
        self.assertEqual(result['status'], 'REPORTED_ACTIVE_ALL_AWARDS')
        self.assertEqual(result['response_sha256'], sha256(raw).hexdigest())
        self.assertFalse(result['issuer_authenticated'])
        self.assertFalse(result['external_authority'])
        for secret in (UEI, 'Synthetic name', 'synthetic=1'):
            self.assertNotIn(secret, repr(result))

    def test_counts_and_ambiguous_rows(self):
        for count in (0, 2, True, '1', None):
            obj = envelope(); obj['totalRecords'] = count
            with self.subTest(count=count), self.assertRaises(ValueError): self.check(obj)
        for rows in ([], None, {}, envelope()['entityData'] * 2):
            obj = envelope(); obj['entityData'] = rows
            with self.subTest(rows=rows), self.assertRaises(ValueError): self.check(obj)

    def test_continuation_and_unknown_sections_rejected(self):
        for key in ('nextLink', 'previousLink'):
            obj = envelope(); obj['links'][key] = 'https://example.invalid/private'
            with self.assertRaises(ValueError): self.check(obj)
        obj = envelope(); obj['entityData'][0]['coreData'] = {}
        with self.assertRaises(ValueError): self.check(obj)
        obj = envelope(); obj['error'] = 'private error'
        with self.assertRaises(ValueError): self.check(obj)

    def test_links_optional_but_not_followed(self):
        obj = envelope(); del obj['links']
        self.assertEqual(self.check(obj)['status'], 'REPORTED_ACTIVE_ALL_AWARDS')
        obj = envelope(); obj['links']['nextLink'] = None
        self.assertEqual(self.check(obj)['status'], 'REPORTED_ACTIVE_ALL_AWARDS')

    def test_nonpublic_mismatch_and_expired(self):
        for key, value in (('ueiSAM', 'ZZZZZZ123456'), ('publicDisplayFlag', 'N')):
            obj = envelope(); obj['entityData'][0]['entityRegistration'][key] = value
            with self.assertRaises(ValueError): self.check(obj)
        obj = envelope(); obj['entityData'][0]['entityRegistration']['registrationExpirationDate'] = '2026-12-05'
        self.assertEqual(self.check(obj)['status'], 'REVIEW_REQUIRED')

    def test_malformed_and_stale_and_halt(self):
        for raw in (b'{}', b'\xff', b' ' * 131073, b'{"totalRecords":1,"totalRecords":1}', b'{"entityData":NaN}'):
            with self.assertRaises(ValueError): self.check(raw=raw)
        with self.assertRaises(ValueError): self.check(observed_at=NOW-timedelta(days=1))
        for halted in (True, None, 0):
            with self.assertRaises(PermissionError): self.check(halted=halted)

    def test_nested_unknown_fields_rejected_and_errors_redacted(self):
        obj = envelope(); obj['entityData'][0]['entityRegistration']['unknown'] = {'secret': 'synthetic secret'}
        with self.assertRaises(ValueError) as error: self.check(obj)
        self.assertNotIn('synthetic secret', str(error.exception))
        obj = envelope(); obj['links']['selfLink'] = 42
        with self.assertRaises(ValueError): self.check(obj)
