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
