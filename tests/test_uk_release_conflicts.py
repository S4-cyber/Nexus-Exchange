import unittest

from nexus_exchange.uk_release_conflicts import adverse_identity, status_conflict


def observation(**changes):
    row = dict(source="uk_tender", key="a" * 64, ocid="ocds-test-1",
               blockers=["ACTIVE_STATUS_UNCONFIRMED"],
               research_candidate_at_collection=False)
    row.update(changes)
    return row


class UKReleaseConflictsTests(unittest.TestCase):
    def test_adverse_status_survives_active_reobservation(self):
        for reason in ("ACTIVE_STATUS_UNCONFIRMED", "NOT_SUPPORTED_TENDER_EVENT",
                       "AWARD_OR_CONTRACT_EVENT_PRESENT"):
            with self.subTest(reason=reason):
                prior = adverse_identity(observation(blockers=[reason]))
                self.assertIsNotNone(prior)
                active = observation(blockers=[], research_candidate_at_collection=True)
                self.assertTrue(status_conflict(active, {prior}))
                self.assertFalse(status_conflict(active, set()))

    def test_source_release_and_process_are_separate(self):
        adverse = {adverse_identity(observation())}
        for changes in (dict(source="uk_contracts"), dict(key="b" * 64),
                        dict(ocid="ocds-test-2"), dict(source="sam", ocid=None)):
            active = observation(blockers=[], research_candidate_at_collection=True, **changes)
            self.assertFalse(status_conflict(active, adverse))

    def test_incomplete_search_is_not_adverse_status_evidence(self):
        for reason in ("COLLECTION_WINDOW_INCOMPLETE", "REPORTED_DEADLINE_PASSED",
                       "REQUESTED_CPV_PREFIX_NOT_REPORTED", "AMBIGUOUS_LATEST_RELEASE"):
            self.assertIsNone(adverse_identity(observation(blockers=[reason])))
        self.assertIsNone(adverse_identity(observation(source="sam", ocid=None)))
        self.assertFalse(status_conflict(observation(), {adverse_identity(observation())}))
