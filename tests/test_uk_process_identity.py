import unittest
from nexus_exchange.uk_release_conflicts import ProcessIdentityReview


def row(source='uk_tender', key='a', ocid='ocds-one'):
    return dict(source=source, key=key * 64, ocid=ocid)


class ProcessIdentityTests(unittest.TestCase):
    def test_conflict_survives_repeated_observations_and_order(self):
        first, other = row(), row(ocid='ocds-two')
        for sequence in ((first, other, first), (other, first, other)):
            review = ProcessIdentityReview()
            for observation in sequence:
                review.observe(observation)
            self.assertTrue(review.conflicts(first))
            self.assertTrue(review.conflicts(other))

    def test_duplicate_process_and_other_provider_or_release_do_not_conflict(self):
        review = ProcessIdentityReview()
        observations = [row(), row(), row(source='uk_contracts', ocid='ocds-two'),
                        row(key='b', ocid='ocds-two'), row(source='sam', ocid=None)]
        for observation in observations:
            review.observe(observation)
        self.assertFalse(any(review.conflicts(r) for r in observations))
        review.observe(row(source='uk_contracts', ocid='ocds-three'))
        self.assertFalse(review.conflicts(row()))
        self.assertTrue(review.conflicts(observations[2]))
