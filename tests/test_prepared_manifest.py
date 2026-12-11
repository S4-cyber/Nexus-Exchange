import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from nexus_exchange import prepared_manifest as pm


def fixture():
    pins = {name: str(i) * 64 for i, name in enumerate(pm.PINS, 1)}
    raw = json.dumps(dict(format="nexus-deal-scenario-v4", **pins), indent=2)
    return dict(format="nexus-prepared-deal-v1", external_authority=False,
        manifest_json=raw, report=dict(format="nexus-deal-report-v4", **pins,
            input_sha256=hashlib.sha256(raw.encode("ascii")).hexdigest(),
            assessment=dict(external_authority=False)))


class PreparedManifestTests(unittest.TestCase):
    def test_exact_bytes_and_no_overwrite(self):
        bundle = fixture()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            pm.export_prepared_manifest(path, bundle, halted=False)
            self.assertEqual(path.read_bytes(), bundle["manifest_json"].encode("ascii"))
            with self.assertRaises(FileExistsError):
                pm.export_prepared_manifest(path, bundle, halted=False)
            self.assertEqual(path.read_bytes(), pm.prepared_manifest_bytes(bundle))

    def test_halt_and_invalid_bundle_leave_no_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            for halted in (True, None, 0):
                with self.subTest(halted=halted), self.assertRaises(PermissionError):
                    pm.export_prepared_manifest(path, None, halted=halted)
            for bad in (None, {}, dict(fixture(), external_authority=True),
                        dict(fixture(), manifest_json="x" * (pm.MAX_BYTES + 1))):
                with self.subTest(kind=type(bad)), self.assertRaises(ValueError):
                    pm.export_prepared_manifest(path, bad, halted=False)
            self.assertFalse(path.exists())

    def test_digest_pin_and_authority_mismatch(self):
        for key in ("input_sha256", *pm.PINS):
            bundle = fixture()
            bundle["report"][key] = "f" * 64
            with self.subTest(key=key), self.assertRaises(ValueError):
                pm.prepared_manifest_bytes(bundle)
        bundle = fixture()
        bundle["report"]["assessment"]["external_authority"] = True
        with self.assertRaises(ValueError):
            pm.prepared_manifest_bytes(bundle)
        bundle = fixture()
        bundle["manifest_json"] += " "
        with self.assertRaises(ValueError):
            pm.prepared_manifest_bytes(bundle)

    def test_malformed_manifest_even_with_matching_digest(self):
        for raw in ('{"format":"nexus-deal-scenario-v4","format":"nexus-deal-scenario-v4"}',
                    '{"value":NaN}', '[]', '{', 'é'):
            bundle = copy.deepcopy(fixture())
            bundle["manifest_json"] = raw
            bundle["report"]["input_sha256"] = hashlib.sha256(raw.encode()).hexdigest()
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                pm.prepared_manifest_bytes(bundle)
