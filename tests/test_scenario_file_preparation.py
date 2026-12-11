import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from nexus_exchange import scenario_import as si

class FilePreparationTests(unittest.TestCase):
    def test_file_preserves_exact_manifest_bytes_and_report(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'declarations.json'
            declarations = {'region': 'US'}
            path.write_text(json.dumps(declarations), encoding='utf-8')
            original = path.read_bytes()
            raw = b'{"format":"nexus-deal-scenario-v4"}'
            report = {'input_sha256': hashlib.sha256(raw).hexdigest()}
            with patch.object(si, 'prepare_full_scenario', return_value=(raw, report)) as prepare:
                result = si.prepare_scenario_file(path, 'unused', halted=False, now=NOW)
            prepare.assert_called_once_with(declarations, 'unused', halted=False, now=NOW)
            self.assertEqual(result['format'], 'nexus-prepared-deal-v1')
            self.assertEqual(result['manifest_json'].encode('ascii'), raw)
            self.assertEqual(result['report'], report)
            self.assertFalse(result['external_authority'])
            self.assertEqual(path.read_bytes(), original)

    def test_halt_precedes_file_access(self):
        with patch.object(si.Path, 'open', side_effect=AssertionError('file opened')):
            for halted in (None, True, 0):
                with self.subTest(halted=halted), self.assertRaises(PermissionError):
                    si.prepare_scenario_file('unused', 'unused', halted=halted, now=NOW)

    def test_invalid_files_do_not_reach_preparation(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(si, 'prepare_full_scenario') as prepare:
            path = Path(directory) / 'declarations.json'
            for raw in (b'{"x":1,"x":2}', b'\xff', b'{"x":NaN}', b'['*2000+b']'*2000, b' '* (si.MAX_BYTES+1)):
                with self.subTest(length=len(raw)):
                    path.write_bytes(raw)
                    with self.assertRaises(ValueError):
                        si.prepare_scenario_file(path, 'unused', halted=False, now=NOW)
            prepare.assert_not_called()

from datetime import datetime, timezone
NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
