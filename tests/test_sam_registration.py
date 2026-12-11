import json
import unittest
from datetime import datetime, timezone, timedelta
from hashlib import sha256

from nexus_exchange.sam_registration import inspect_registration

NOW = datetime(2026, 12, 4, 20, tzinfo=timezone.utc)
UEI = 'ABCDEF123456'


def record(**changes):
    row = dict(ueiSAM=UEI, samRegistered='Yes', registrationStatus='Active',
               publicDisplayFlag='Y', exclusionStatusFlag='N', ueiStatus='Active',
               purposeOfRegistrationCode='Z2', registrationExpirationDate='2027-01-01',
               activationDate='2026-01-01', legalBusinessName='Synthetic private detail')
    row.update(changes)
    return json.dumps({'entityRegistration': row}).encode()


class RegistrationTests(unittest.TestCase):
    def check(self, raw=None, **kwargs):
        args = dict(expected_uei=UEI, observed_at=NOW, now=NOW, halted=False)
        args.update(kwargs)
        return inspect_registration(record() if raw is None else raw, **args)

    def test_positive_is_only_reported_not_verified(self):
        raw = record()
        result = self.check(raw)
        self.assertEqual(result['status'], 'REPORTED_ACTIVE_ALL_AWARDS')
        self.assertEqual(result['evidence_sha256'], sha256(raw).hexdigest())
        self.assertFalse(result['issuer_authenticated'])
        self.assertFalse(result['external_authority'])
        self.assertNotIn(UEI, repr(result))
        self.assertNotIn('Synthetic private detail', repr(result))

    def test_identity_and_nonpublic_rejected(self):
        for raw in (record(ueiSAM='ZZZZZZ123456'), record(publicDisplayFlag='N'),
                    record(publicDisplayFlag=None)):
            with self.assertRaises(ValueError):
                self.check(raw)

    def test_registration_holds(self):
        for changes in (dict(samRegistered='No'), dict(registrationStatus='Expired'),
                        dict(exclusionStatusFlag='Y'), dict(exclusionStatusFlag=None),
                        dict(ueiStatus='Inactive'), dict(purposeOfRegistrationCode='Z1'),
                        dict(registrationExpirationDate='2026-12-04'),
                        dict(activationDate='2026-12-05')):
            with self.subTest(changes=changes):
                self.assertEqual(self.check(record(**changes))['status'], 'REVIEW_REQUIRED')

    def test_freshness_and_halt(self):
        for observed in (NOW+timedelta(seconds=1), NOW-timedelta(days=1), NOW.replace(tzinfo=None)):
            with self.assertRaises(ValueError):
                self.check(observed_at=observed)
        for halt in (True, None, 0):
            with self.assertRaises(PermissionError):
                self.check(halted=halt)

    def test_malformed_and_extra_sections_rejected(self):
        for raw in (b'{}', b'[]', b'\xff', b' '*65537,
                    b'{"entityRegistration":{},"entityRegistration":{}}',
                    record()[:-1]+b',"coreData":{}}',
                    record(registrationExpirationDate='20270101'), record(activationDate=None),
                    record(samRegistered=1), record(purposeOfRegistrationCode=float('nan'))):
            with self.subTest(raw=raw[:100]):
                with self.assertRaises(ValueError):
                    self.check(raw)

    def test_missing_required_fields_never_positive(self):
        obj = json.loads(record())
        for field in tuple(obj['entityRegistration']):
            if field == 'legalBusinessName':
                continue
            copy = json.loads(record())
            del copy['entityRegistration'][field]
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.check(json.dumps(copy).encode())

    def test_no_implicit_source_or_identity(self):
        for uei in ('abcdef123456', '', 'ABCDEF1234567', None):
            with self.assertRaises(ValueError):
                self.check(expected_uei=uei)
