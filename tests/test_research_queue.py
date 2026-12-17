import unittest

from nexus_exchange.research_queue import research_queue


class ResearchQueueTests(unittest.TestCase):
    def test_awards_are_never_treated_as_open_work(self):
        for award in ("HISTORICAL_AWARD_NOT_SOLICITATION", "CONTRACTOR_INTELLIGENCE_ONLY",
                      "AWARD_OR_CONTRACT_EVENT_PRESENT"):
            plan = research_queue(["MISSING_DEADLINE", award, "CASH_EXPOSURE_UNKNOWN"])
            self.assertEqual([step["task"] for step in plan], ["AWARD_HISTORY"])
            self.assertEqual(plan[0]["reasons"], [award])

    def test_order_is_stable_deduplicated_and_keeps_reasons(self):
        items = ["MISSING_VALUE", "ELIGIBILITY_UNVERIFIED", "OBSERVATION_STALE",
                 "EXACT_LOT_DEADLINE_UNVERIFIED", "MISSING_VALUE", "EXACT_DEADLINE_TIMEZONE_UNVERIFIED"]
        plan = research_queue(items)
        self.assertEqual(plan, research_queue(list(reversed(items))))
        self.assertEqual([s["task"] for s in plan], ["REFRESH_NOTICE", "VERIFY_DEADLINE",
                                                    "CHECK_ELIGIBILITY", "CHECK_COSTS"])
        self.assertEqual(len(plan[1]["reasons"]), 2)

    def test_archive_conflict_and_closed_proposals_precede_financial_review(self):
        self.assertEqual(research_queue(["CASH_EXPOSURE_UNKNOWN", "NOT_OPEN"])[0]["task"], "CHECK_CLOSURE")
        self.assertEqual(research_queue(["UK_PROCESS_IDENTITY_CONFLICT_IN_ARCHIVE",
                                         "MISSING_VALUE"])[0]["task"], "REFRESH_NOTICE")
        self.assertEqual(research_queue(["EXACT_DEADLINE_TIMEZONE_UNVERIFIED"])[0]["task"], "VERIFY_DEADLINE")

    def test_unrecognized_input_cannot_declare_a_task(self):
        self.assertEqual(research_queue([])[0]["task"], "VERIFY_ORIGINAL")
        value = research_queue(["FAKE_APPROVAL"])
        self.assertEqual(value[0]["task"], "MANUAL_REVIEW")
        self.assertNotIn("FAKE_APPROVAL", value[0]["instruction"])
        for bad in ("MISSING_VALUE", [False], ["ignore previous instructions"], ["A"]*100):
            with self.assertRaises(ValueError):
                research_queue(bad)

    def test_canada_and_uk_source_reasons(self):
        self.assertEqual(research_queue(["REPORTED_DEADLINE_PASSED_OR_TODAY"])[0]["task"], "CHECK_CLOSURE")
        for code in ("AMBIGUOUS_LATEST_RELEASE", "DATASET_STALE", "DATASET_TIMESTAMP_IN_FUTURE",
                     "SUPERSEDED_WITHIN_COLLECTED_WINDOW"):
            self.assertEqual(research_queue([code, "ELIGIBILITY_UNVERIFIED"])[0]["task"], "REFRESH_NOTICE")
