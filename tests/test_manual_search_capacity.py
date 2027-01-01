"""Synthetic manual Scout requests must stop before consuming provider quota."""
import sqlite3
from threading import Event
import unittest
from unittest.mock import Mock, patch

import desktop
from nexus_exchange import sam_search
from nexus_exchange.event_store import EventStore
from nexus_exchange.lead_store import ArchiveCapacityError, LeadStore, MAX_BATCH
from nexus_exchange.operator_capabilities import CSV_ID
from nexus_exchange.scout_discovery import build_plan, resolve_query
import test_sam_search as sam
from test_scout_discovery import NOW, profile


class ManualSearchCapacityTests(unittest.TestCase):
    def setUp(self):
        self.events = EventStore(":memory:")
        self.addCleanup(self.events.close)
        self.leads = LeadStore(":memory:")
        self.addCleanup(self.leads.db.close)
        self.stop = Event()
        clock = patch("desktop.datetime")
        clock.start().now.return_value = NOW
        self.addCleanup(clock.stop)
        declared = profile()
        plan = build_plan(declared, CSV_ID, now=NOW, halted=False)
        option = next(r for r in plan["options"] if r["source"] == "sam")
        self.discovery = dict(plan=plan, option_id=option["option_id"], profile=declared)
        _, self.query = resolve_query(plan, option["option_id"], declared, now=NOW, halted=False)
        self.transport = Mock(return_value=(200, sam.page([sam.notice()])))
        self.work = Mock(side_effect=self.search)

    def search(self, *, halted):
        self.assertIs(halted, False)
        return sam_search.search(self.query, sam.KEY, approved=True, halt_check=self.stop.is_set,
                                 clock=lambda: NOW, transport=self.transport)

    def dispatch(self, *, planned=False):
        return desktop.run_logged(self.events, self.stop, work=self.work, target="Scout research",
                                  lead_store=self.leads, discovery=self.discovery if planned else None)

    def saved(self):
        return self.leads.db.execute(
            "SELECT (SELECT count(*) FROM scout_observations_v1), "
            "(SELECT count(*) FROM scout_search_receipts_v1)").fetchone()

    def test_insufficient_observation_room_stops_before_manual_request(self):
        with patch("nexus_exchange.lead_store.MAX_ROWS", MAX_BATCH - 1):
            with self.assertRaisesRegex(RuntimeError, "observation slots"):
                self.dispatch()
        self.work.assert_not_called()
        self.transport.assert_not_called()
        self.assertEqual(self.saved(), (0, 0))
        self.assertEqual([e["state"] for e in self.events.read()], ["queued", "running", "failed"])

    def test_one_batch_and_one_receipt_fit_then_only_manual_search_can_run(self):
        with patch("nexus_exchange.discovery_history.MAX_RECEIPTS", 1):
            with patch("nexus_exchange.lead_store.MAX_ROWS", MAX_BATCH):
                self.assertEqual(self.dispatch(planned=True)["returned"], 1)
            self.assertEqual(self.saved(), (1, 1))
            with self.assertRaisesRegex(RuntimeError, "receipt archive is full"):
                self.dispatch(planned=True)
            self.work.assert_called_once()
            self.assertEqual(self.dispatch()["returned"], 1)
            self.assertEqual(self.transport.call_count, 2)
            self.assertEqual(self.saved(), (1, 1))

    def test_unreadable_archive_withholds_request_and_sensitive_details(self):
        with patch.object(self.leads, "capacity_status", side_effect=sqlite3.OperationalError("private")):
            with self.assertRaisesRegex(RuntimeError, "could not be verified") as caught:
                self.dispatch(planned=True)
        self.assertNotIn("private", str(caught.exception))
        self.work.assert_not_called()
        self.assertEqual(self.saved(), (0, 0))

    def test_halt_during_count_cancels_before_dispatch(self):
        original = self.leads.capacity_status

        def counting(**kwargs):
            result = original(**kwargs)
            self.stop.set()
            return result

        with patch.object(self.leads, "capacity_status", side_effect=counting):
            self.assertEqual(self.dispatch(), ())
        self.work.assert_not_called()
        self.assertEqual(self.events.read()[-1]["state"], "cancelled")

    def test_halt_inside_manual_insert_rolls_back_and_cancels(self):
        self.leads.db.create_function("stop_now", 0, self.stop.set)
        self.leads.db.execute("CREATE TEMP TRIGGER stop AFTER INSERT ON scout_observations_v1 "
                              "BEGIN SELECT stop_now(); END")
        self.assertEqual(self.dispatch(), ())
        self.transport.assert_called_once()
        self.assertEqual(self.saved(), (0, 0))
        self.assertEqual(self.events.read()[-1]["state"], "cancelled")

    def test_space_lost_during_search_still_rolls_back(self):
        def race(**kwargs):
            result = self.search(**kwargs)
            change = patch("nexus_exchange.lead_store.MAX_ROWS", 0)
            change.start()
            self.addCleanup(change.stop)
            return result

        self.work.side_effect = race
        with self.assertRaises(ArchiveCapacityError):
            self.dispatch(planned=True)
        self.transport.assert_called_once()
        self.assertEqual(self.saved(), (0, 0))
        self.assertEqual(self.events.read()[-1]["state"], "failed")

    def test_offline_task_never_checks_scout_capacity(self):
        with patch.object(LeadStore, "capacity_status", side_effect=AssertionError):
            result = desktop.run_logged(self.events, self.stop, work=lambda **kw: {"format": "offline"})
        self.assertEqual(result, {"format": "offline"})
        self.assertEqual(self.events.read()[-1]["state"], "succeeded")
