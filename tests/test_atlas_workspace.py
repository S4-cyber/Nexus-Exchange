"""Integration with the guarded JSON reader and local Atlas details projection."""
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from nexus_exchange.atlas_workspace import details_text, review_selected_manifest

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
