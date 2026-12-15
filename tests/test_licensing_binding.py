import unittest
from copy import deepcopy
from nexus_exchange.licensing_binding import build_candidate, validate_binding


def candidate():
    return dict(source='sam', key='a'*64, observation_sha256='b'*64,
                title='Synthetic notice', source_url='https://example.invalid/notice',
                retrieved_at='2026-12-04T00:00:00+00:00',
                blockers=['HISTORICAL_OBSERVATION_REVALIDATION_REQUIRED'],
                requirements=None, status='REVIEW_REQUIRED',
                execution_eligible=False, external_authority=False)


def queue(*rows):
    return dict(format='nexus-licensing-scout-queue-v1',
                evaluated_at='2026-12-04T01:00:00+00:00',
                returned=len(rows), candidates=list(rows), external_authority=False)


class LicensingBindingTests(unittest.TestCase):
    def test_exact_observation_bound_pending(self):
        row = candidate()
        before = deepcopy(row)
        bound = build_candidate(row, queue(row), 'owner-llc')
        self.assertEqual(row, before)
        self.assertEqual(bound['scout']['observation_sha256'], row['observation_sha256'])
        self.assertEqual(bound['scout']['key'], row['key'])
        self.assertEqual(bound['state'], 'pending')
        self.assertIsNone(bound['requirements'])
        self.assertIsNone(bound['evidence_sha256'])
        validate_binding(bound)

    def test_observation_drift_rejected_and_new_pin_same_identity(self):
        row = candidate()
        changed = dict(row, observation_sha256='c'*64, title='Changed notice')
        with self.assertRaises(ValueError):
            build_candidate(row, queue(changed), 'owner-llc')
        first = build_candidate(row, queue(row), 'owner-llc')
        second = build_candidate(changed, queue(changed), 'owner-llc')
        self.assertEqual(first['id'], second['id'])
        self.assertNotEqual(first['scout'], second['scout'])
        self.assertNotEqual(first['id'], build_candidate(row, queue(row), 'other-llc')['id'])

    def test_missing_duplicate_and_mismatched_queue_rejected(self):
        row = candidate()
        for report in (queue(), queue(row, row), dict(queue(row), returned=True),
                       dict(queue(row), external_authority=0),
                       dict(queue(row), evaluated_at='2026-12-03T00:00:00+00:00')):
            with self.subTest(report=report), self.assertRaises(ValueError):
                build_candidate(row, report, 'owner-llc')

    def test_untrusted_claims_never_accepted(self):
        for field, value in [('external_authority', 0), ('execution_eligible', True),
                             ('requirements', []), ('status', 'CONFIRMED'),
                             ('source', 'usaspending'), ('observation_sha256', 'bad'),
                             ('retrieved_at', '2026-12-04'), ('blockers', []),
                             ('source_url', 'https://user:password@example.invalid/')]:
            row = dict(candidate(), **{field: value})
            with self.subTest(field=field), self.assertRaises(ValueError):
                build_candidate(row, queue(row), 'owner-llc')

    def test_bound_row_cannot_be_promoted_or_retargeted(self):
        row = candidate()
        bound = build_candidate(row, queue(row), 'owner-llc')
        for field, value in [('state', 'confirmed'), ('requirements', []),
                             ('entity', 'other-llc'), ('id', 'other-id'),
                             ('reviewed_on', '2026-12-04'), ('evidence_sha256', 'd'*64)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_binding(dict(bound, **{field: value}))

    def test_invalid_entity_and_oversized_metadata_rejected(self):
        row = candidate()
        for entity in ('', 'Owner', 'a'*65, None):
            with self.subTest(entity=entity), self.assertRaises(ValueError):
                build_candidate(row, queue(row), entity)
        for bad in (dict(row, title='a'*161), dict(row, source_url='https://example.invalid/'+'a'*512)):
            with self.assertRaises(ValueError):
                build_candidate(bad, queue(bad), 'owner-llc')


if __name__ == '__main__':
    unittest.main()
