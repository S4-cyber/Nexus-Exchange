"""Native SAM research presets; no inferred classifications or authority."""
from datetime import datetime, timedelta, timezone
import unittest
from nexus_exchange.discovery_phrases import SAM_TITLE_TERMS, sam_starter_scope


class SamStarterPolicyTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)

    def test_rotation_covers_each_term_and_both_solicitation_types(self):
        observed = set()
        for hour in range(2 * len(SAM_TITLE_TERMS)):
            start, end, term, kind = sam_starter_scope(self.now + timedelta(hours=hour))
            self.assertEqual((end-start).days, 30)
            self.assertLessEqual(end, (self.now+timedelta(hours=hour)).date())
            observed.add((term, kind))
        self.assertEqual(observed, {(term, kind) for term in SAM_TITLE_TERMS for kind in ('k', 'o')})
        self.assertNotIn('csv', SAM_TITLE_TERMS)
        self.assertNotIn('json', SAM_TITLE_TERMS)

    def test_explicit_saved_terms_take_precedence(self):
        terms = ['data processing', 'software']
        observed = {sam_starter_scope(self.now+timedelta(hours=i), terms)[2:] for i in range(4)}
        self.assertEqual(observed, {(term, kind) for term in terms for kind in ('k', 'o')})
        self.assertEqual(terms, ['data processing', 'software'])

    def test_utc_window_and_input_bounds(self):
        local = self.now.astimezone(timezone(timedelta(hours=-8)))
        self.assertEqual(sam_starter_scope(local), sam_starter_scope(self.now))
        for terms in (None, 'software', ['secret@invalid'], [' software'], ['x'], ['data', 'data'], ['data\n'], ['x'*49], ['xy']*25):
            with self.subTest(terms=terms), self.assertRaises(ValueError):
                sam_starter_scope(self.now, terms)
        with self.assertRaises(ValueError):
            sam_starter_scope(self.now.replace(tzinfo=None))
