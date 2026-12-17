"""Release-oriented integration of the autonomous Scout cycle and local work."""
import csv
import io
import socket
import unittest
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from offline_tripwire import forbid_python_network


class OfflineTripwireTests(unittest.TestCase):
    def test_offline_work_and_patch_restoration(self):
        original = socket.getaddrinfo
        with forbid_python_network():
            self.assertEqual(sum([1, 2]), 3)
        self.assertIs(socket.getaddrinfo, original)

    def test_caught_dns_attempt_still_fails_acceptance(self):
        original = socket.getaddrinfo
        with self.assertRaisesRegex(AssertionError, "network attempt"):
            with forbid_python_network():
                with self.assertRaises(AssertionError):
                    socket.getaddrinfo("example.invalid", 443)
        self.assertIs(socket.getaddrinfo, original)

    def test_caught_connect_attempt_still_fails_acceptance(self):
        with socket.socket() as client:
            with self.assertRaisesRegex(AssertionError, "network attempt"):
                with forbid_python_network():
                    with self.assertRaises(AssertionError):
                        client.connect_ex(("127.0.0.1", 9))


class LaunchAcceptanceTests(unittest.TestCase):
    def test_owned_transaction_and_executable_proof(self):
        from nexus_exchange.genesis_diagnostic import run_diagnostic
        from nexus_exchange.preview_bundle import verify_genesis_self_test
        from nexus_exchange.lead_store import _digest, _json

        with forbid_python_network():
            proof = run_diagnostic(confirmed=True)
        digest = proof["report_sha256"]
        self.assertEqual(verify_genesis_self_test(proof, expected_sha=digest), digest)
        self.assertTrue({"FIXTURE_DISCOVERY", "COUNCIL_REVIEW_ONLY", "CORRESPONDENCE_REPLAY_DENIED",
                         "ACTUAL_LOCAL_ARTIFACT", "SCOPED_OBLIGATION_PROVENANCE",
                         "EMERGENCY_HALT_DENIES", "VERIFIED_BACKUP_RESTORE", "EXACT_SETTLEMENT",
                         "FINAL_LEDGER_STABLE"} <= set(proof["checks"]))
        self.assertEqual((proof["hypothetical_received_cents"], proof["hypothetical_outstanding_cents"]),
                         (20000, 0))
        self.assertFalse(proof["revenue_realized"])
        self.assertFalse(proof["external_authority"])
        altered = {k: v for k, v in proof.items() if k != "report_sha256"}
        altered["external_authority"] = True
        altered["report_sha256"] = _digest(_json(altered))
        with self.assertRaises(ValueError):
            verify_genesis_self_test(altered)

    def test_autonomous_cycle_from_owned_sources_to_work_and_recovery(self):
        from nexus_exchange.activity_feed import ActivityFeed, finding_key
        from nexus_exchange.cycle_history import BRIEF, CycleHistory, encode, latest
        from nexus_exchange.cycle_journal import describe_outcome
        from nexus_exchange.engagement import cycle
        from nexus_exchange.engagement_files import folder, INBOX, OUTPUTS
        from nexus_exchange.event_store import EventStore, read_projection
        from nexus_exchange.lead_store import LeadStore
        from nexus_exchange.scout_discovery import SOURCE_LABELS
        from nexus_exchange.source_dashboard import project_sources
        from test_lead_store import NOW, reports

        with TemporaryDirectory(prefix="nexus-launch-owned-") as scratch, forbid_python_network():
            directory = Path(scratch).resolve()
            _, _, uk, canada = reports()
            by_source = {"uk_tender": uk, "canada": canada}
            calls, stages = [], []
            def search(source, *args):
                calls.append(source)
                return by_source[source]
            inbox = folder(directory, INBOX)
            (inbox / "owned.json").write_bytes(b'[{"id":"001","name":"Alpha"},{"id":"002","name":"Beta"}]')
            (inbox / "held.csv").write_bytes(b"id\n=formula\n")
            one = cycle(directory, lambda: False, stages.append, default_search=search, clock=lambda: NOW)
            self.assertEqual(calls, ["uk_tender", "canada"])
            self.assertEqual(one["status"], "Completed")
            self.assertEqual(one["external_actions"], 0)
            self.assertEqual(sum(row["saved"] for row in one["sources"]), 2)
            self.assertEqual({row["source"] for row in one["shortlist"]}, set(by_source))
            self.assertTrue(stages)
            self.assertEqual((one["jobs"]["produced"], one["jobs"]["held"]), (1, 1))
            out = folder(directory, OUTPUTS)
            artifact, = out.glob("*.csv")
            original = artifact.read_bytes()
            self.assertEqual(list(csv.reader(io.StringIO(original.decode("utf-8"), newline=""))),
                             [["id", "name"], ["001", "Alpha"], ["002", "Beta"]])
            calls.clear()
            two = cycle(directory, lambda: False, stages.append, default_search=search, clock=lambda: NOW)
            self.assertEqual(calls, ["uk_tender", "canada"])
            self.assertNotEqual(one["cycle_id"], two["cycle_id"])
            self.assertEqual(two["shortlist"], one["shortlist"])
            self.assertEqual(sum(row["saved"] for row in two["sources"]), 0)
            self.assertEqual((two["jobs"]["produced"], two["jobs"]["existing"], two["jobs"]["held"]), (0, 1, 1))
            self.assertEqual(list(out.glob("*.csv")), [artifact])
            self.assertEqual(artifact.read_bytes(), original)
            self.assertEqual(latest(directory), two)
            with LeadStore.open_read_only(directory / "scout-leads.sqlite3") as store:
                retained = store.browse(now=NOW, halted=False)
                self.assertEqual(retained["matched"], 2)
                self.assertTrue(all(row["execution_eligible"] is False and row["external_authority"] is False
                                    for row in retained["leads"]))
            with closing(EventStore(directory / "events.sqlite3")) as journal:
                history = lambda: read_projection(journal.db)["history"]
                for brief in (one, two):
                    self.assertEqual(describe_outcome(brief, history),
                                     "Journal: succeeded (report digest matches; local evidence only)")
                self.assertEqual(CycleHistory(journal.db).read(sha256(encode(one)).hexdigest()), one)
                groups, _, available, omitted = project_sources(ActivityFeed(journal.db).snapshot(), SOURCE_LABELS)
                self.assertTrue(available)
                self.assertEqual(omitted, 0)
                for source, report in by_source.items():
                    self.assertEqual([row[0] for row in groups[source]],
                                     [finding_key(source, report["leads"][0]["notice_id"])])
            before = (directory / BRIEF).read_bytes()
            calls.clear()
            with self.assertRaises(PermissionError):
                cycle(directory, lambda: bool(calls), stages.append, default_search=search, clock=lambda: NOW)
            self.assertEqual(calls, ["uk_tender"])
            self.assertEqual((directory / BRIEF).read_bytes(), before)
            self.assertEqual(artifact.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
