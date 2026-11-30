"""Integration with the guarded JSON reader and local Atlas details projection."""
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from nexus_exchange.atlas_workspace import (details_text, review_selected_manifest,
    organizations_text, review_selected_organizations)

NOW = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)


def fixture():
    codes = [dict(scheme="CPV", code="30200000")]
    buyer = dict(scheme="EXAMPLE", identifier="buyer", name="Synthetic buyer",
                 roles=["buyer"], classifications=codes, regions=["US-CA"],
                 currency="USD", capacity="2000", source_url="https://example.org/buyer",
                 observed_at=NOW.isoformat())
    supplier = dict(buyer, identifier="supplier", name="Synthetic supplier",
                    roles=["supplier"], capacity="999", source_url="https://example.org/supplier")
    return json.dumps(dict(format="nexus-atlas-review-v1",
        opportunity=dict(source="example", external_id="fixture-1", title="Synthetic notice",
                         source_url="https://example.org/notice", retrieved_at=NOW.isoformat(),
                         deadline="2026-12-01T12:00:00Z", currency="USD", amount="1000"),
        buyer=buyer, suppliers=[supplier], classifications=codes, region="US-CA")).encode("utf-8")


class AtlasWorkspaceTests(unittest.TestCase):
    def test_actual_local_json_reader_and_details(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory).resolve() / "atlas.json"
            raw = fixture()
            path.write_bytes(raw)
            result = review_selected_manifest(path, halt_check=lambda: False, clock=lambda: NOW)
            self.assertEqual(path.read_bytes(), raw)
            self.assertEqual(len(result.rows), 1)
            text = details_text(result, result.rows[0])
            for fragment in ("NO INDEPENDENT VERIFICATION OR AUTHORITY", result.manifest_sha256,
                             "https://example.org/notice", "https://example.org/buyer",
                             "https://example.org/supplier", "SUPPLIER_CAPACITY_INSUFFICIENT"):
                self.assertIn(fragment, text)
            self.assertNotIn(str(path), text)
            path.write_bytes(b" " * (256 * 1024 + 1))
            with self.assertRaises(ValueError):
                review_selected_manifest(path, halt_check=lambda: False, clock=lambda: NOW)

    def test_halt_precedes_file_access_and_rechecks_after_read(self):
        target = "nexus_exchange.atlas_workspace.read_selected_csv"
        with patch(target, return_value=fixture()) as reader:
            with self.assertRaises(PermissionError):
                review_selected_manifest("unused", halt_check=lambda: True)
            reader.assert_not_called()
            state = iter((False, True))
            with self.assertRaises(PermissionError):
                review_selected_manifest("unused", halt_check=lambda: next(state))
            reader.assert_called_once()

    def test_halt_after_evaluation_withholds_result(self):
        state = iter((False, False, False, True))
        with patch("nexus_exchange.atlas_workspace.read_selected_csv", return_value=fixture()):
            with self.assertRaises(PermissionError):
                review_selected_manifest("unused", halt_check=lambda: next(state), clock=lambda: NOW)

    def test_real_scout_archive_binding_and_superseded_selection(self):
        from nexus_exchange.lead_store import LeadStore
        from test_lead_store import reports, NOW as ARCHIVE_NOW
        from datetime import timedelta
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            path, archive = root / "atlas.json", root / "scout-leads.sqlite3"
            data = json.loads(fixture())
            data.pop("opportunity")
            data["format"] = "nexus-atlas-scout-declarations-v1"
            path.write_text(json.dumps(data), encoding="utf-8")
            report = reports()[0]
            with LeadStore(archive) as store:
                store.record(report, now=ARCHIVE_NOW, halted=False)
                lead = store.browse(now=ARCHIVE_NOW, source="sam", halted=False)["leads"][0]
            scope = (lead["source"], lead["key"], lead["observation_sha256"])
            def review():
                return review_selected_manifest(path, halt_check=lambda: False, clock=lambda: ARCHIVE_NOW,
                    scout_scope=scope, archive_path=archive)
            result = review()
            self.assertEqual(result.opportunity.title, lead["title"])
            self.assertEqual(result.scout_observation_sha256, scope[2])
            self.assertFalse(result.rows[0].eligible_for_review)
            self.assertIn(scope[2], details_text(result))
            newer = dict(report, leads=[dict(report["leads"][0],
                retrieved_at=(ARCHIVE_NOW+timedelta(minutes=1)).isoformat(), title="Superseded notice")])
            with LeadStore(archive) as store:
                store.record(newer, now=ARCHIVE_NOW+timedelta(minutes=1), halted=False)
            with self.assertRaises(ValueError):
                review()


class AtlasOrganizationWorkspaceTests(unittest.TestCase):
    def test_real_guarded_file_and_minimal_projection(self):
        from test_ocds_parties import manifest, NOW as CLAIM_NOW
        from hashlib import sha256
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory).resolve() / "compiled.json"
            raw = json.dumps(manifest()).encode()
            path.write_bytes(raw)
            reviews = review_selected_organizations(path, halt_check=lambda: False,
                                                     clock=lambda: CLAIM_NOW)
            row, = reviews
            self.assertEqual(row.manifest_sha256, sha256(raw).hexdigest())
            self.assertEqual(path.read_bytes(), raw)
            self.assertFalse(row.independently_verified)
            self.assertFalse(row.external_authority)
            text = organizations_text(reviews)
            for fragment in (row.opportunity_key, row.release_key, row.manifest_sha256,
                             row.claims[0].organization_key, "SOURCE_ASSERTED_ORGANIZATIONS_ONLY",
                             "Not linked to a saved Scout observation", "NO INDEPENDENT VERIFICATION"):
                self.assertIn(fragment, text)
            for private in ("private@example.org", "Unretained name", str(path)):
                self.assertNotIn(private, text)
            path.write_bytes(b" " * (256 * 1024 + 1))
            with self.assertRaises(ValueError):
                review_selected_organizations(path, halt_check=lambda: False, clock=lambda: CLAIM_NOW)

    def test_halt_before_read_and_after_read(self):
        from test_ocds_parties import manifest, NOW as CLAIM_NOW
        raw = json.dumps(manifest()).encode()
        with patch("nexus_exchange.atlas_workspace.read_selected_csv", return_value=raw) as reader:
            with self.assertRaises(PermissionError):
                review_selected_organizations("unused", halt_check=lambda: None)
            reader.assert_not_called()
            state = iter((False, True))
            with self.assertRaises(PermissionError):
                review_selected_organizations("unused", halt_check=lambda: next(state))
            reader.assert_called_once()
            state = iter((False, False, False, True))
            with self.assertRaises(PermissionError):
                review_selected_organizations("unused", halt_check=lambda: next(state),
                                              clock=lambda: CLAIM_NOW)



class AtlasCompiledArchiveWorkspaceTests(unittest.TestCase):
    def setup_manifest(self, root):
        from test_ocds_parties import manifest, NOW as CLAIM_NOW
        from nexus_exchange.pipeline import evaluate_snapshots
        data = manifest()
        second = manifest()["releases"][0]
        second.update(ocid="ocds-test-2", id="compiled-2")
        data["releases"].append(second)
        path = root / "compiled.json"
        path.write_bytes(json.dumps(data).encode())
        observations = [r.observation for r in evaluate_snapshots(data["publisher"],
            data["releases"], data["source_url"], data["retrieved_at"],
            now=CLAIM_NOW, halted=False)]
        return data, path, observations, CLAIM_NOW

    def test_all_exact_matches_read_only_and_no_party_authentication(self):
        from nexus_exchange.opportunity_archive import OpportunityArchive
        import sqlite3
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            data, path, observations, now = self.setup_manifest(root)
            archive_path = root / "archive #.sqlite3"
            with OpportunityArchive(archive_path) as archive:
                archive.record(observations)
            original = archive_path.read_bytes()
            def review():
                return review_selected_organizations(path, halt_check=lambda: False,
                    clock=lambda: now, compiled_archive_path=archive_path)
            rows = review()
            self.assertEqual(len(rows), 2)
            for row in rows:
                self.assertIsNotNone(row.archive_observation_sha256)
                self.assertIn("PARTY_CLAIMS_NOT_ARCHIVED", row.holds)
                self.assertFalse(row.external_authority)
                self.assertFalse(row.independently_verified)
            text = organizations_text(rows)
            self.assertIn("Saved compiled observation SHA-256:", text)
            self.assertIn("party claims were not archived", text)
            self.assertNotIn(str(archive_path), text)
            self.assertNotIn("private@example.org", text)
            self.assertEqual(archive_path.read_bytes(), original)
            with OpportunityArchive.open_read_only(archive_path) as archive:
                with self.assertRaises(sqlite3.OperationalError):
                    archive.db.execute("DELETE FROM observations_v1")
            data["releases"][0]["parties"][0]["identifier"]["id"] = "different"
            path.write_bytes(json.dumps(data).encode())
            changed = review()
            self.assertEqual([r.archive_observation_sha256 for r in changed],
                             [r.archive_observation_sha256 for r in rows])
            self.assertTrue(all("PARTY_CLAIMS_NOT_ARCHIVED" in r.holds for r in changed))

    def test_missing_archive_not_created_and_partial_match_rejected(self):
        from nexus_exchange.opportunity_archive import OpportunityArchive
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            data, path, observations, now = self.setup_manifest(root)
            archive_path = root / "archive.sqlite3"
            def review():
                return review_selected_organizations(path, halt_check=lambda: False,
                    clock=lambda: now, compiled_archive_path=archive_path)
            with self.assertRaisesRegex(ValueError, "COMPILED_ARCHIVE_UNAVAILABLE"):
                review()
            self.assertFalse(archive_path.exists())
            with OpportunityArchive(archive_path) as archive:
                archive.record(observations[:1])
            with self.assertRaisesRegex(ValueError, "MISSING_OR_CHANGED"):
                review()
            with OpportunityArchive(archive_path) as archive:
                archive.record(observations[1:])
            self.assertEqual(len(review()), 2)
            data["releases"][1]["tender"]["title"] = "Changed synthetic notice"
            path.write_bytes(json.dumps(data).encode())
            with self.assertRaisesRegex(ValueError, "MISSING_OR_CHANGED"):
                review()

    def test_halt_before_archive_access_and_after_comparison(self):
        from nexus_exchange.opportunity_archive import OpportunityArchive
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            _, path, observations, now = self.setup_manifest(root)
            archive_path = root / "archive.sqlite3"
            with OpportunityArchive(archive_path) as archive:
                archive.record(observations)
            state = iter((False, False, True))
            with patch.object(OpportunityArchive, "open_read_only") as reader, \
                    patch("nexus_exchange.atlas_workspace.read_selected_csv", return_value=path.read_bytes()):
                with self.assertRaises(PermissionError):
                    review_selected_organizations(path, halt_check=lambda: next(state),
                        clock=lambda: now, compiled_archive_path=archive_path)
                reader.assert_not_called()
            # Guarded reader itself invokes the halt callback; isolate that boundary
            # to exercise the final check after the actual SQLite comparison.
            state = iter((False, False, False, False, True))
            with patch("nexus_exchange.atlas_workspace.read_selected_csv", return_value=path.read_bytes()):
                with self.assertRaises(PermissionError):
                    review_selected_organizations(path, halt_check=lambda: next(state),
                        clock=lambda: now, compiled_archive_path=archive_path)
