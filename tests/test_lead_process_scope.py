"""Provider-scoped archived UK process evidence, using owned transport fixtures."""
import tempfile
from datetime import timedelta
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from nexus_exchange.lead_store import LeadStore
from nexus_exchange import fts_search, cf_search
import test_fts_search as fts
import test_cf_search as cf

NOW=fts.NOW
OCID=cf.OCID
OPTS=dict(approved=True,halt_check=lambda:False,clock=lambda:NOW)


def fts_report(*rows):
    return fts_search.search(fts.QUERY,transport=Mock(return_value=(200,fts.page(list(rows)))),**OPTS)


def cf_report(*rows):
    return cf_search.search(cf.QUERY,transport=Mock(return_value=(200,cf.page(list(rows)))),**OPTS)


class LeadProcessScopeTests(unittest.TestCase):
    def test_scope_before_limit_and_restart(self):
        older=fts.release(1,ocid=OCID,date="2026-11-24T08:00:00Z")
        newer=fts.release(2,ocid=OCID,date="2026-11-24T09:00:00Z")
        unrelated=fts.release(3)
        foreign=cf.release(hours=1,tag="award",status="complete")
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"leads.sqlite3"
            with LeadStore(path) as store:
                store.record(fts_report(older,newer,unrelated),now=NOW,halted=False)
                store.record(cf_report(foreign),now=NOW,halted=False)
            with LeadStore(path) as store:
                all_rows=store.browse(now=NOW,halted=False)["leads"]
                rows={row["notice_id"]:row for row in all_rows}
                self.assertIn("LATER_UK_EVENT_IN_ARCHIVE",rows[older["id"]]["blockers"])
                self.assertNotIn("LATER_UK_EVENT_IN_ARCHIVE",rows[newer["id"]]["blockers"])
                scoped=store.browse(now=NOW,source="uk_tender",process_id=OCID,halted=False)
                self.assertEqual(scoped["process_filter"],OCID)
                self.assertIs(scoped["process_history_complete"],False)
                self.assertEqual(scoped["matched"],2)
                self.assertEqual({row["notice_id"] for row in scoped["leads"]},{older["id"],newer["id"]})
                limited=store.browse(now=NOW,source="uk_tender",process_id=OCID,limit=1,halted=False)
                self.assertEqual(limited["leads"],scoped["leads"][:1])
                self.assertTrue(limited["truncated"])
                other=store.browse(now=NOW,source="uk_contracts",process_id=OCID,halted=False)
                self.assertEqual([row["notice_id"] for row in other["leads"]],[foreign["id"]])
                missing=store.browse(now=NOW,source="uk_tender",process_id="ocds-unknown",halted=False)
                self.assertEqual(missing["leads"],[])
                self.assertFalse(missing["process_history_complete"])
                self.assertTrue(all(row["external_authority"] is False and row["execution_eligible"] is False
                    and row["research_candidate"] is False for row in scoped["leads"]))

    def test_same_source_ties_preserved_not_cross_source_ties(self):
        one=fts.release(1,ocid=OCID)
        two=fts.release(2,ocid=OCID)
        foreign=cf.release(hours=3)
        with LeadStore(":memory:") as store:
            store.record(fts_report(one,two),now=NOW,halted=False)
            store.record(cf_report(foreign),now=NOW,halted=False)
            rows={row["notice_id"]:row for row in store.browse(now=NOW,halted=False)["leads"]}
            for row in (one,two):
                self.assertIn("AMBIGUOUS_UK_EVENT_IN_ARCHIVE",rows[row["id"]]["blockers"])
            self.assertNotIn("AMBIGUOUS_UK_EVENT_IN_ARCHIVE",rows[foreign["id"]]["blockers"])

    def test_invalid_filter_and_halt_fail_closed(self):
        with LeadStore(":memory:") as store:
            for source,process in ((None,OCID),("sam",OCID),("uk_tender",""),("uk_tender",True),
                    ("uk_contracts",OCID+" "),("uk_tender","ocds-"+"x"*241)):
                with self.subTest(source=source,process=process),self.assertRaises(ValueError):
                    store.browse(now=NOW,source=source,process_id=process,halted=False)
            with self.assertRaises(PermissionError):
                store.browse(now=NOW,source="uk_tender",process_id=OCID,halted=True)

    def test_unrelated_corruption_still_fails_closed(self):
        with LeadStore(":memory:") as store:
            store.record(fts_report(fts.release(1,ocid=OCID),fts.release(2)),now=NOW,halted=False)
            store.db.execute("UPDATE scout_observations_v1 SET payload='{}' WHERE payload LIKE ?",
                ('%'+fts.release(2)["ocid"]+'%',))
            with self.assertRaisesRegex(ValueError,"integrity mismatch"):
                store.browse(now=NOW,source="uk_tender",process_id=OCID,halted=False)

    def test_adverse_status_survives_reobservation_and_restart(self):
        inactive=fts.release(1,ocid=OCID,tender=dict(title="Synthetic digital service",
            status="cancelled",tenderPeriod=dict(endDate="2026-12-02T12:00:00Z")))
        active=fts.release(1,ocid=OCID)
        later=NOW+timedelta(minutes=1)
        repeated=fts_report(active)
        repeated["leads"][0]["retrieved_at"]=later.isoformat()
        self.assertTrue(repeated["leads"][0]["research_candidate"])
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"leads.sqlite3"
            with LeadStore(path) as store:
                store.record(fts_report(inactive),now=NOW,halted=False)
                store.record(repeated,now=later,halted=False)
            with LeadStore(path) as store:
                result=store.browse(now=later,source="uk_tender",process_id=OCID,halted=False)
                row=result["leads"][0]
                self.assertIn("UK_RELEASE_STATUS_CONFLICT_IN_ARCHIVE",row["blockers"])
                self.assertTrue(row["research_candidate_at_collection"])
                self.assertFalse(row["execution_eligible"])
                distinct=fts.release(2,ocid=OCID,date="2026-11-24T10:00:00Z")
                store.record(fts_report(distinct),now=later,halted=False)
                rows={r["notice_id"]:r for r in store.browse(now=later,source="uk_tender",
                    process_id=OCID,halted=False)["leads"]}
                self.assertNotIn("UK_RELEASE_STATUS_CONFLICT_IN_ARCHIVE",rows[distinct["id"]]["blockers"])
                self.assertIn("UK_RELEASE_STATUS_CONFLICT_IN_ARCHIVE",rows[active["id"]]["blockers"])

    def test_council_and_ranking_hold_conflicting_status(self):
        from nexus_exchange.checklist_store import context_for
        from nexus_exchange.owner_profile import ProfileStore
        from nexus_exchange.review_ranking import RankingStore
        from nexus_exchange.scenario_council import ScenarioCouncil
        from test_owner_profile import profile
        from test_cash_feasibility import scenario
        from test_schedule_feasibility import plan
        inactive=fts.release(1,ocid=OCID,tender=dict(title="Synthetic digital service",
            status="cancelled",tenderPeriod=dict(endDate="2026-12-02T12:00:00Z")))
        active=fts.release(1,ocid=OCID)
        later=NOW+timedelta(minutes=1)
        repeated=fts_report(active)
        repeated["leads"][0]["retrieved_at"]=later.isoformat()
        owner=profile()
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            with ProfileStore(root/"owner-profile.sqlite3") as profiles:
                profiles.save(owner,halted=False)
            with RankingStore(root/"scout-leads.sqlite3") as store:
                store.record(fts_report(inactive),now=NOW,halted=False)
                store.record(repeated,now=later,halted=False)
                lead=store.browse(now=later,profile=owner,source="uk_tender",halted=False)["leads"][0]
                key=store.save(context_for(lead),scenario(),plan(),profile=owner,now=later,halted=False)
                ranked=store.rank_review(profile=owner,now=later,halted=False)["rows"][0]
                self.assertEqual(ranked["review_tier"],"SOURCE_REVIEW_REQUIRED")
                self.assertIn("UK_RELEASE_STATUS_CONFLICT_IN_ARCHIVE",ranked["reasons"])
            council=ScenarioCouncil(root,halt_check=lambda:False,clock=lambda:later)
            snapshot=council.inspect(key)
            self.assertEqual(snapshot["source_hold"],"SOURCE_REVIEW_REQUIRED")
            self.assertEqual(snapshot["criteria"][0]["state"],"LOCAL_CHECK_FAILS")
            self.assertIn("UK_RELEASE_STATUS_CONFLICT_IN_ARCHIVE",snapshot["reasons"])
            self.assertFalse(snapshot["external_authority"])
            self.assertFalse((root/"council.sqlite3").exists())


    def test_process_reassignment_holds_council_and_ranking(self):
        from nexus_exchange.checklist_store import context_for
        from nexus_exchange.owner_profile import ProfileStore
        from nexus_exchange.review_ranking import RankingStore
        from nexus_exchange.scenario_council import ScenarioCouncil
        from test_owner_profile import profile
        from test_cash_feasibility import scenario
        from test_schedule_feasibility import plan
        original=fts.release(1,ocid=OCID)
        revised=fts.release(1,ocid="ocds-reassigned-process")
        later=NOW+timedelta(minutes=1)
        repeated=fts_report(revised)
        repeated["leads"][0]["retrieved_at"]=later.isoformat()
        self.assertTrue(repeated["leads"][0]["research_candidate"])
        owner=profile()
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            with ProfileStore(root/"owner-profile.sqlite3") as profiles:
                profiles.save(owner,halted=False)
            with RankingStore(root/"scout-leads.sqlite3") as store:
                store.record(fts_report(original),now=NOW,halted=False)
                store.record(repeated,now=later,halted=False)
                lead=store.browse(now=later,source="uk_tender",process_id=revised["ocid"],
                                  profile=owner,halted=False)["leads"][0]
                self.assertIn("UK_PROCESS_IDENTITY_CONFLICT_IN_ARCHIVE",lead["blockers"])
                self.assertNotIn("UK_RELEASE_STATUS_CONFLICT_IN_ARCHIVE",lead["blockers"])
                key=store.save(context_for(lead),scenario(),plan(),profile=owner,now=later,halted=False)
                ranked=store.rank_review(profile=owner,now=later,halted=False)["rows"][0]
                self.assertEqual(ranked["review_tier"],"SOURCE_REVIEW_REQUIRED")
                self.assertIn("UK_PROCESS_IDENTITY_CONFLICT_IN_ARCHIVE",ranked["reasons"])
            council=ScenarioCouncil(root,halt_check=lambda:False,clock=lambda:later)
            snapshot=council.inspect(key)
            self.assertEqual(snapshot["source_hold"],"SOURCE_REVIEW_REQUIRED")
            self.assertEqual(snapshot["criteria"][0]["state"],"LOCAL_CHECK_FAILS")
            self.assertIn("UK_PROCESS_IDENTITY_CONFLICT_IN_ARCHIVE",snapshot["reasons"])
            self.assertFalse(snapshot["external_authority"])
