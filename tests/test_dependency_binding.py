import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from nexus_exchange.dependency_binding import inspect_dependency_binding


def encode(value):
    return json.dumps(value, sort_keys=True).encode()


def digest(value):
    return hashlib.sha256(value).hexdigest()


class DependencyBindingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = b'synthetic dll bytes'
        (self.root / 'actual.dll').write_bytes(self.data)
        self.scope = dict(runtime_sha256='a'*64, model_manifest_sha256='b'*64,
                          revision='c'*40, platform='windows-x64')
        self.records = {'alias.dll': self.record('alias.dll')}

    def record(self, name, **changes):
        value = dict(schema=1, name=name, **self.scope, windows_build='10.0.26100.1',
                     resolved_name='actual.dll', resolved_sha256=digest(self.data))
        value.update(changes)
        return encode(value)

    def inspect(self, **changes):
        names = sorted(self.records)
        policy = encode(dict(schema=1, **self.scope,
            imports=[dict(binary='llama-cli.exe', dlls=names)],
            external=[dict(name=name, evidence_sha256=digest(self.records[name])) for name in names]))
        args = dict(expected_sha256=digest(policy), runtime_sha256=self.scope['runtime_sha256'],
                    model_manifest_sha256=self.scope['model_manifest_sha256'],
                    revision=self.scope['revision'], windows_build='10.0.26100.1',
                    records=self.records, byte_budget=1024, timeout_seconds=30,
                    approved=True, halt_check=lambda: False)
        args.update(changes)
        return inspect_dependency_binding(self.root, policy, **args)

    def test_real_bytes_and_alias_binding_without_authority(self):
        result = self.inspect()
        self.assertEqual(result.bindings, (('alias.dll', 'actual.dll', digest(self.data)),))
        self.assertEqual(result.measurement.files, (('actual.dll', digest(self.data)),))
        self.assertEqual(result.evidence.record_count, 1)
        for flag in ('loader_verified', 'os_build_verified', 'execution_authority', 'external_authority'):
            self.assertFalse(getattr(result, flag))

    def test_aliases_measure_unique_file_once_per_pass(self):
        self.records['other.dll'] = self.record('other.dll')
        result = self.inspect(byte_budget=len(self.data))
        self.assertEqual(len(result.bindings), 2)
        self.assertEqual(result.measurement.file_count, 1)
        self.assertEqual(result.measurement.total_bytes, len(self.data))

    def test_conflicting_alias_pins_rejected_before_file_io(self):
        self.records['other.dll'] = self.record('other.dll', resolved_sha256='f'*64)
        with patch('nexus_exchange.dependency_binding.inspect_dependency_files') as measure:
            with self.assertRaises(ValueError):
                self.inspect()
            measure.assert_not_called()

    def test_wrong_or_missing_file_rejected(self):
        path = self.root / 'actual.dll'
        path.write_bytes(b'wrong')
        with self.assertRaises(ValueError):
            self.inspect()
        path.unlink()
        with self.assertRaises(OSError):
            self.inspect()

    def test_altered_or_wrong_scope_records_never_measured(self):
        with patch('nexus_exchange.dependency_binding.inspect_dependency_files') as measure:
            with self.assertRaises(ValueError):
                self.inspect(records={'alias.dll': self.record('alias.dll', resolved_sha256='f'*64)})
            self.records['alias.dll'] = self.record('alias.dll', windows_build='10.0.26000.1')
            with self.assertRaises(ValueError):
                self.inspect()
            measure.assert_not_called()

    def test_original_mapping_mutation_cannot_change_validated_snapshot(self):
        calls = 0
        def halt():
            nonlocal calls
            calls += 1
            if calls == 3:
                self.records['alias.dll'] = self.record('alias.dll', resolved_sha256='f'*64)
            return False
        self.assertEqual(self.inspect(halt_check=halt).measurement.file_count, 1)

    def test_empty_set_and_budget(self):
        with self.assertRaises(ValueError):
            self.inspect(byte_budget=1)
        self.records.clear()
        self.assertEqual(self.inspect().measurement.file_count, 0)

    def test_halt_and_deadline(self):
        with patch('nexus_exchange.dependency_binding.inspect_dependency_files') as measure:
            with self.assertRaises(PermissionError):
                self.inspect(approved=False)
            with self.assertRaises(PermissionError):
                self.inspect(halt_check=lambda: True)
            with patch('nexus_exchange.dependency_binding.monotonic', side_effect=[0, 31]):
                with self.assertRaises(TimeoutError):
                    self.inspect()
            measure.assert_not_called()
