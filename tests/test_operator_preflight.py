import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from nexus_exchange.operator_preflight import inspect_operator


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


class OperatorPreflightTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.model = b'model'
        self.runtime = b'runtime'
        self.policy = json.dumps(dict(schema=1, runtime_sha256=digest(self.runtime),
            model_manifest_sha256=digest(self.model), revision='a'*40, platform='windows-x64',
            imports=[dict(binary='llama-cli.exe', dlls=[])], external=[])).encode()
        self.requirements = json.dumps(dict(manifest_sha256=digest(self.model),
            runtime_sha256=digest(self.runtime), compute='cpu', cpu_threads=2,
            ram_mib=4096, disk_mib=1024, vram_mib=0)).encode()
        self.pack = SimpleNamespace(manifest_sha256=digest(self.model),
            capability='reasoning', backend='llama_cpp', file_count=1)
        self.bundle = SimpleNamespace(runtime_sha256=digest(self.runtime),
            model_manifest_sha256=digest(self.model), revision='a'*40,
            platform='windows-x64', static_imports=(('llama-cli.exe', ()),),
            unbundled_imports=())
        self.review = SimpleNamespace(policy_sha256=digest(self.policy),
            runtime_sha256=digest(self.runtime), model_manifest_sha256=digest(self.model),
            external_count=0)
        self.capacity = SimpleNamespace(manifest_sha256=digest(self.model),
            runtime_sha256=digest(self.runtime), state='FIT_ESTIMATE')
        self.calls = Mock()
        observer = patch('nexus_exchange.windows_build._observe', return_value='10.0.26100.1234')
        self.observe = observer.start()
        self.addCleanup(observer.stop)
        for name, result in [('inspect_pack', self.pack), ('inspect_runtime', self.bundle),
                             ('review_dependencies', self.review), ('assess_capacity', self.capacity)]:
            child = Mock(return_value=result)
            self.calls.attach_mock(child, name)
            p = patch('nexus_exchange.operator_preflight.' + name, child)
            p.start()
            self.addCleanup(p.stop)
        self.calls.attach_mock(Mock(return_value=b'fresh report'), 'report')

    def run_preflight(self, **updates):
        args = dict(model_directory=self.root, runtime_directory=self.root,
            model_manifest=self.model, model_pin=digest(self.model),
            runtime_manifest=self.runtime, runtime_pin=digest(self.runtime),
            dependency_policy=self.policy, dependency_pin=digest(self.policy),
            requirements_raw=self.requirements, requirements_pin=digest(self.requirements),
            windows_build='10.0.26100.1234', evidence_records={},
            dependency_directory=self.root, dependency_budget=4096,
            host_report=self.calls.report, model_budget=4096, runtime_budget=4096,
            timeout_seconds=30, approved=True, halt_check=lambda: False)
        args.update(updates)
        return inspect_operator(**args)

    def test_sequence_and_non_authority(self):
        result = self.run_preflight()
        self.assertEqual([c[0] for c in self.calls.mock_calls], ['inspect_pack',
            'inspect_runtime', 'review_dependencies', 'report', 'assess_capacity'])
        self.assertIs(result.capacity, self.capacity)
        self.assertEqual(self.observe.call_count, 4)
        self.assertEqual(result.windows_build_observation.windows_build, '10.0.26100.1234')
        self.assertFalse(result.windows_build_observation.os_attested)
        self.assertEqual(result.dependency_evidence.record_count, 0)
        self.assertEqual(result.dependency_binding.measurement.file_count, 0)
        self.assertIs(result.dependency_binding.evidence, result.dependency_evidence)
        self.assertFalse(result.dependency_binding.loader_verified)
        self.assertFalse(result.dependency_evidence.binary_bytes_verified)
        self.assertEqual(result.state, 'FIT_ESTIMATE')
        self.assertFalse(result.execution_authority)
        self.assertFalse(result.external_authority)
        self.assertFalse(result.launch_ready)
        self.assertEqual(self.calls.review_dependencies.call_args.kwargs['static_imports'],
                         self.bundle.static_imports)
        self.assertIs(self.calls.assess_capacity.call_args.args[1], self.pack)

    def test_decline_and_invalid_pins_stop_before_io(self):
        for changes, error in [(dict(approved=False), PermissionError),
                               (dict(halt_check=lambda: None), PermissionError),
                               (dict(model_pin='f'*64), ValueError),
                               (dict(runtime_pin='f'*64), ValueError),
                               (dict(dependency_pin='f'*64), ValueError),
                               (dict(requirements_pin='f'*64), ValueError),
                               (dict(timeout_seconds=True), ValueError)]:
            with self.subTest(changes=changes), self.assertRaises(error):
                self.run_preflight(**changes)
        self.assertEqual(self.calls.mock_calls, [])
        self.observe.assert_not_called()

    def test_cpu_scope_and_duplicate_fields(self):
        for raw in (self.requirements.replace(b'"cpu"', b'"cuda"'),
                    self.requirements.replace(b'"cpu_threads": 2', b'"cpu_threads": 2, "cpu_threads": 2'),
                    self.requirements.replace(digest(self.model).encode(), b'f'*64)):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.run_preflight(requirements_raw=raw, requirements_pin=digest(raw))
        self.assertEqual(self.calls.mock_calls, [])

    def test_unsupported_pack_never_inspects_runtime(self):
        self.pack.capability = 'vision'
        with self.assertRaises(ValueError):
            self.run_preflight()
        self.assertEqual([c[0] for c in self.calls.mock_calls], ['inspect_pack'])

    def test_dependency_failure_prevents_hardware_read(self):
        self.calls.review_dependencies.side_effect = ValueError('policy mismatch')
        with self.assertRaises(ValueError):
            self.run_preflight()
        self.calls.report.assert_not_called()

    def test_halt_between_stages(self):
        stopped = False
        def inspect(*args, **kwargs):
            nonlocal stopped
            stopped = True
            return self.pack
        self.calls.inspect_pack.side_effect = inspect
        with self.assertRaises(PermissionError):
            self.run_preflight(halt_check=lambda: stopped)
        self.calls.inspect_runtime.assert_not_called()

    def test_shared_deadline_expires_between_stages(self):
        clock = Mock(return_value=0)
        def inspect(*args, **kwargs):
            clock.return_value = 31
            return self.pack
        self.calls.inspect_pack.side_effect = inspect
        with patch('nexus_exchange.operator_preflight.monotonic', clock):
            with self.assertRaises(TimeoutError):
                self.run_preflight()
        self.calls.inspect_runtime.assert_not_called()

    def test_wrong_initial_build_stops_before_file_inspection(self):
        self.observe.return_value = '10.0.26000.1'
        with self.assertRaisesRegex(ValueError, 'WINDOWS_BUILD_MISMATCH'):
            self.run_preflight()
        self.assertEqual(self.calls.mock_calls, [])

    def test_changed_build_after_capacity_prevents_receipt(self):
        self.observe.side_effect = ['10.0.26100.1234'] * 3 + ['10.0.26100.1235']
        with self.assertRaisesRegex(ValueError, 'WINDOWS_BUILD_MISMATCH'):
            self.run_preflight()
        self.calls.assess_capacity.assert_called_once()
        self.assertEqual(self.observe.call_count, 4)

    def test_unsupported_os_stops_before_file_inspection(self):
        self.observe.side_effect = ValueError('WINDOWS_BUILD_UNSUPPORTED')
        with self.assertRaisesRegex(ValueError, 'WINDOWS_BUILD_UNSUPPORTED'):
            self.run_preflight()
        self.assertEqual(self.calls.mock_calls, [])

    def test_insufficient_capacity_is_not_a_fit(self):
        self.capacity.state = 'INSUFFICIENT'
        result = self.run_preflight()
        self.assertEqual(result.state, 'INSUFFICIENT')
        self.assertFalse(result.launch_ready)

    def test_mismatched_runtime_receipt_stops_review(self):
        self.bundle.model_manifest_sha256 = 'f'*64
        with self.assertRaises(ValueError):
            self.run_preflight()
        self.calls.review_dependencies.assert_not_called()


class OperatorPreflightIntegrationTests(unittest.TestCase):
    @patch('nexus_exchange.windows_build._observe', return_value='10.0.26100.1234')
    def test_real_fixture_files_and_fresh_capacity(self, observe):
        from datetime import datetime, timezone
        from test_pe_preflight import fixture_pe
        from test_pe_imports import import_fixture
        from test_runtime_build_lock import fixture_lock, encode

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model_dir, runtime_dir = root / 'model', root / 'runtime'
            model_dir.mkdir()
            runtime_dir.mkdir()
            dependency_dir = root / 'dependencies'
            dependency_dir.mkdir()
            dll_bytes = b'synthetic external dependency, never loaded'
            (dependency_dir / 'kernel32.dll').write_bytes(dll_bytes)
            weights = b'GGUF\x03\x00\x00\x00' + b'synthetic weights, not a usable model'
            (model_dir / 'weights.gguf').write_bytes(weights)
            model = encode(dict(schema=1, capability='reasoning', backend='llama_cpp',
                revision='b'*40, files=[dict(name='weights.gguf', size=len(weights), sha256=digest(weights))]))
            files = {'llama-cli.exe': import_fixture((b'kernel32.dll',)), 'ggml.dll': fixture_pe(True),
                     'LICENSE.txt': b'fixture license'}
            def rows():
                return [dict(name=n, size=len(d), sha256=digest(d)) for n, d in files.items()]
            files['build-lock.json'] = encode(fixture_lock(files=rows()))
            for name, data in files.items():
                (runtime_dir / name).write_bytes(data)
            runtime = encode(dict(schema=1, backend='llama_cpp', platform='windows-x64',
                revision='a'*40, model_manifest_sha256=digest(model), files=rows()))
            scope = dict(runtime_sha256=digest(runtime), model_manifest_sha256=digest(model),
                revision='a'*40, platform='windows-x64')
            build = '10.0.26100.1234'
            record = encode(dict(schema=1, **scope, name='kernel32.dll', windows_build=build,
                resolved_name='kernel32.dll', resolved_sha256=digest(dll_bytes)))
            policy = encode(dict(schema=1, **scope,
                imports=[dict(binary='ggml.dll', dlls=[]),
                         dict(binary='llama-cli.exe', dlls=['kernel32.dll'])],
                external=[dict(name='kernel32.dll', evidence_sha256=digest(record))]))
            requirements = encode(dict(manifest_sha256=digest(model), runtime_sha256=digest(runtime),
                compute='cpu', cpu_threads=2, ram_mib=4096, disk_mib=1024, vram_mib=0))
            def report():
                return encode(dict(schema=1, captured_at=datetime.now(timezone.utc).isoformat(),
                    logical_cpus=8, ram_total_mib=32768, ram_free_mib=16384,
                    disk_free_mib=20000, accelerators=None))
            callback = Mock(side_effect=report)
            args = dict(model_directory=model_dir, runtime_directory=runtime_dir,
                model_manifest=model, model_pin=digest(model), runtime_manifest=runtime,
                runtime_pin=digest(runtime), dependency_policy=policy, dependency_pin=digest(policy),
                requirements_raw=requirements, requirements_pin=digest(requirements),
                windows_build=build, evidence_records={'kernel32.dll': record},
                dependency_directory=dependency_dir, dependency_budget=4096,
                host_report=callback, model_budget=4096, runtime_budget=65536,
                timeout_seconds=30, approved=True, halt_check=lambda: False)
            result = inspect_operator(**args)
            self.assertEqual(result.state, 'FIT_ESTIMATE')
            self.assertFalse(result.launch_ready)
            self.assertFalse(result.runtime.runtime_validated)
            self.assertFalse(result.pack.model_validated)
            self.assertFalse(result.dependency_review.loader_verified)
            self.assertEqual(result.dependency_evidence.record_count, 1)
            self.assertFalse(result.dependency_evidence.evidence_authenticated)
            self.assertEqual(result.dependency_binding.measurement.files,
                             (('kernel32.dll', digest(dll_bytes)),))
            self.assertFalse(result.dependency_binding.os_build_verified)
            self.assertEqual(result.windows_build_observation.windows_build, build)
            self.assertFalse(result.windows_build_observation.loader_verified)
            self.assertEqual(observe.call_count, 4)
            callback.assert_called_once_with()
            callback.reset_mock()
            with self.assertRaises(ValueError):
                inspect_operator(**dict(args, evidence_records={}))
            callback.assert_not_called()
            callback.reset_mock()
            (dependency_dir / 'kernel32.dll').write_bytes(b'changed dependency')
            with self.assertRaises(ValueError):
                inspect_operator(**args)
            callback.assert_not_called()
            (dependency_dir / 'kernel32.dll').write_bytes(dll_bytes)
            (model_dir / 'weights.gguf').write_bytes(weights[:-1] + b'x')
            with self.assertRaises(ValueError):
                inspect_operator(**args)
            callback.assert_not_called()
