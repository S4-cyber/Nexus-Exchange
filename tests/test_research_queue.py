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

    def test_unusable_observations_never_prompt_for_price_or_owner_review(self):
        for hold, task in (("SUPERSEDED_ARCHIVE_OBSERVATION", "CHECK_LATEST"),
                           ("NOT_SOLICITATION", "CHECK_NOTICE_TYPE"),
                           ("NOT_SUPPORTED_TENDER_EVENT", "CHECK_NOTICE_TYPE"),
                           ("NOT_SUPPORTED_COMPETITION", "CHECK_NOTICE_TYPE")):
            with self.subTest(hold=hold):
                codes = ["OWNER_APPROVAL_REQUIRED", "MISSING_VALUE", hold, "MISSING_DEADLINE"]
                self.assertEqual([s["task"] for s in research_queue(codes)], [task])
        self.assertEqual(research_queue(["SUPERSEDED_ARCHIVE_OBSERVATION",
                                         "CONTRACTOR_INTELLIGENCE_ONLY"])[0]["task"], "AWARD_HISTORY")

    def test_next_check_is_fixed_text_specific_to_the_reported_gap(self):
        from nexus_exchange.research_queue import next_check
        for code, phrase in (("EXACT_LOT_DEADLINE_UNVERIFIED", "each lot"),
                             ("EXACT_DEADLINE_TIMEZONE_UNVERIFIED", "time zone"),
                             ("DATASET_STALE", "dataset"),
                             ("UK_PROCESS_IDENTITY_CONFLICT_IN_ARCHIVE", "process ID"),
                             ("COLLECTION_WINDOW_INCOMPLETE", "incomplete")):
            with self.subTest(code=code):
                line = next_check([code, "OWNER_APPROVAL_REQUIRED"])
                self.assertTrue(line.startswith("Next check — "))
                self.assertIn(phrase, line)
                self.assertNotIn("OWNER_APPROVAL_REQUIRED", line)
        self.assertNotIn("SEND_IMMEDIATELY", next_check(["SEND_IMMEDIATELY"]))

    def test_six_provider_fixtures_round_trip_without_task_or_authority_changes(self):
        from copy import deepcopy
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import Mock
        import test_sam_search as sam
        import test_ted_search as ted
        import test_canada_search as canada
        import test_cf_search as cf
        import test_fts_search as fts
        import test_usaspending_search as spending
        from nexus_exchange.lead_store import LeadStore
        from nexus_exchange.research_queue import next_check

        fixtures = (
            (sam, (200, sam.page([sam.notice()])), "CHECK_ELIGIBILITY"),
            (ted, (200, ted.page([ted.notice()])), "VERIFY_DEADLINE"),
            (canada, (200, canada.dataset([canada.notice()]), canada.MODIFIED), "VERIFY_DEADLINE"),
            (cf, (200, cf.page([cf.release()])), "VERIFY_ORIGINAL"),
            (fts, (200, fts.page([fts.release()])), "VERIFY_ORIGINAL"),
            (spending, (200, spending.page([spending.award()])), "AWARD_HISTORY"),
        )
        with TemporaryDirectory() as folder:
            path = Path(folder) / "saved.sqlite3"
            with LeadStore(path) as store:
                for fixture, response, expected in fixtures:
                    with self.subTest(source=fixture.__name__):
                        transport = Mock(return_value=response)
                        args = [fixture.QUERY, sam.KEY] if fixture is sam else [fixture.QUERY]
                        report = fixture.search(*args, transport=transport, approved=True,
                                                halt_check=lambda: False, clock=lambda: sam.NOW)
                        transport.assert_called_once()
                        saved = deepcopy(report)
                        lead, = report["leads"]
                        first = research_queue(lead["blockers"])[0]
                        self.assertEqual(first["task"], expected)
                        self.assertEqual(next_check(lead["blockers"]), "Next check — " + first["instruction"])
                        self.assertEqual(report, saved)
                        store.record(report, now=sam.NOW, halted=False)
            before = path.read_bytes()
            with LeadStore.open_read_only(path) as archive:
                rows = archive.browse(now=sam.NOW, halted=False)["leads"]
                self.assertEqual(len(rows), 6)
                for row in rows:
                    first = research_queue(row["blockers"])[0]
                    self.assertNotEqual(first["task"], "MANUAL_REVIEW")
                    self.assertIs(row["execution_eligible"], False)
                    self.assertIs(row["external_authority"], False)
                    self.assertIn("OWNER_APPROVAL_REQUIRED", row["blockers"])
                    if row["source"] == "usaspending":
                        self.assertEqual(first["task"], "AWARD_HISTORY")
            self.assertEqual(before, path.read_bytes())

    def test_canada_missing_date_and_unknown_status_get_distinct_checks(self):
        from unittest.mock import Mock
        import test_canada_search as canada
        from nexus_exchange.research_queue import next_check

        for field, expected in ((canada.CLOSING, "date, time and time zone"),
                                (canada.STATUS_FIELDS[0], "open status")):
            with self.subTest(field=field):
                raw = canada.dataset([canada.notice(**{field: ""})])
                report = canada.search(canada.QUERY, transport=Mock(return_value=(200, raw, canada.MODIFIED)),
                                       clock=lambda: canada.NOW, approved=True, halt_check=lambda: False)
                row, = report["leads"]
                self.assertFalse(row["research_candidate"])
                self.assertIn(expected, next_check(row["blockers"]))
