import unittest
from datetime import date
from copy import deepcopy
from nexus_exchange.licensing import import_candidates, review, deactivate, project, empty, validate

NOW = date(2026, 12, 4)
PIN = 'a' * 64
REQ = dict(category='government', jurisdiction='us', qualification='sam-registration')
CREDENTIAL = dict(id='c1', entity='business-a', **REQ, reference='PRIVATE-001',
                  source='https://example.invalid/register', starts='2026-01-01', expires='2027-01-01')
OPPORTUNITY = dict(id='o1', entity='business-a', title='Synthetic contract',
                   source='https://example.invalid/opportunity', requirements=[REQ])


def fixture():
    return import_candidates(empty(), dict(version=1, credentials=[CREDENTIAL], opportunities=[OPPORTUNITY]))


class LicensingTests(unittest.TestCase):
    def test_upload_never_confirms(self):
        self.assertEqual(project(fixture(), NOW)['opportunities'][0]['status'], 'REVIEW_REQUIRED')
        bad = deepcopy(CREDENTIAL)
        bad['state'] = 'confirmed'
        with self.assertRaises(ValueError):
            import_candidates(empty(), dict(version=1, credentials=[bad], opportunities=[]))

    def test_current_exact_scope_then_deactivation(self):
        state = review(fixture(), 'opportunities', 'o1', NOW, PIN, confirmed=True)
        self.assertEqual(project(state, NOW)['opportunities'][0]['status'], 'LICENSE_HOLD')
        state = review(state, 'credentials', 'c1', NOW, PIN, confirmed=True)
        result = project(state, NOW)
        self.assertEqual(result['opportunities'][0]['status'], 'CURRENT_REVIEWED_LICENSE')
        self.assertFalse(result['external_authority'])
        self.assertNotIn('PRIVATE-001', repr(result))
        state = deactivate(state, 'c1')
        self.assertEqual(project(state, NOW)['opportunities'][0]['status'], 'LICENSE_HOLD')
        with self.assertRaises(ValueError):
            review(state, 'credentials', 'c1', NOW, PIN, confirmed=True)

    def test_no_requirement_is_reviewed_not_inferred(self):
        no = dict(OPPORTUNITY, id='o2', requirements=[])
        unknown = dict(OPPORTUNITY, id='o3', requirements=None)
        state = import_candidates(fixture(), dict(version=1, credentials=[], opportunities=[no, unknown]))
        state = review(state, 'opportunities', 'o2', NOW, PIN, confirmed=True)
        rows = project(state, NOW)['opportunities']
        self.assertEqual(rows[0]['status'], 'NO_REVIEWED_REQUIREMENT')
        self.assertEqual(rows[0]['id'], 'o2')
        with self.assertRaises(ValueError):
            review(state, 'opportunities', 'o3', NOW, PIN, confirmed=True)

    def test_expiry_stale_future_and_wrong_entity(self):
        s = review(fixture(), 'opportunities', 'o1', NOW, PIN, confirmed=True)
        s = review(s, 'credentials', 'c1', NOW, PIN, confirmed=True)
        for day in (date(2026, 12, 3), date(2027, 1, 1), date(2027, 2, 1)):
            self.assertNotEqual(project(s, day)['opportunities'][0]['status'], 'CURRENT_REVIEWED_LICENSE')
        changed = deepcopy(s)
        changed['credentials'][0]['entity'] = 'other-business'
        self.assertEqual(project(changed, NOW)['opportunities'][0]['status'], 'LICENSE_HOLD')

    def test_dynamic_categories_and_halt(self):
        req = dict(category='transport', jurisdiction='us', qualification='carrier-authority')
        o = dict(OPPORTUNITY, id='o2', requirements=[req])
        s = import_candidates(fixture(), dict(version=1, credentials=[], opportunities=[o]))
        p = project(s, NOW, halted=True)
        self.assertIn('transport', p['categories'])
        self.assertTrue(all(x['status'] == 'PAUSED' for x in p['opportunities']))

    def test_renewal_invalidates_confirmation_and_preserves_other_records(self):
        s = review(fixture(), 'credentials', 'c1', NOW, PIN, confirmed=True)
        new = dict(CREDENTIAL, expires='2028-01-01')
        s = import_candidates(s, dict(version=1, credentials=[new], opportunities=[]))
        self.assertEqual(s['credentials'][0]['state'], 'pending')
        self.assertEqual(len(s['opportunities']), 1)
        with self.assertRaises(ValueError):
            review(s, 'credentials', 'c1', NOW, PIN, confirmed=1)

    def test_duplicate_and_malformed_rejected(self):
        with self.assertRaises(ValueError):
            import_candidates(empty(), dict(version=1, credentials=[CREDENTIAL, CREDENTIAL], opportunities=[]))
        bad = deepcopy(fixture())
        bad['credentials'][0]['expires'] = '2026-1-1'
        with self.assertRaises(ValueError):
            validate(bad)

    def test_unchanged_refresh_preserves_manual_review_and_inactivity(self):
        s = review(fixture(), 'credentials', 'c1', NOW, PIN, confirmed=True)
        incoming = dict(version=1, credentials=[CREDENTIAL], opportunities=[])
        self.assertEqual(import_candidates(s, incoming), s)
        s = deactivate(s, 'c1')
        self.assertEqual(import_candidates(s, incoming), s)
        self.assertEqual(s['credentials'][0]['evidence_sha256'], PIN)

    def test_review_deadline_is_earlier_of_validity_and_freshness(self):
        s = review(fixture(), 'credentials', 'c1', NOW, PIN, confirmed=True)
        row = project(s, NOW)['credentials'][0]
        self.assertEqual(row['days_until_expiry'], 28)
        self.assertEqual(row['days_until_recheck'], 28)
