import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from nexus_exchange.runtime_bundle import inspect_runtime
from test_pe_preflight import fixture_pe, changed
from test_runtime_build_lock import fixture_lock, encode


def digest(data):
    return hashlib.sha256(data).hexdigest()


class RuntimeBundleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.files = {'llama-cli.exe': fixture_pe(),
                      'ggml.dll': fixture_pe(True),
                      'LICENSE.txt': b'fixture license'}
        outputs = [dict(name=n, size=len(d), sha256=digest(d))
                   for n, d in self.files.items()]
        self.files['build-lock.json'] = encode(fixture_lock(files=outputs))
        for name, data in self.files.items():
            (self.root / name).write_bytes(data)
        self.manifest = dict(schema=1, backend='llama_cpp', platform='windows-x64',
                             revision='a'*40, model_manifest_sha256='b'*64,
                             files=[dict(name=n, size=len(d), sha256=digest(d))
                                    for n, d in self.files.items()])

    def inspect(self, raw=None, **kwargs):
        if raw is None:
            raw = json.dumps(self.manifest).encode()
        args = dict(expected_sha256=digest(raw), model_manifest_sha256='b'*64,
                    approved=True, halt_check=lambda: False,
                    byte_budget=4096, timeout_seconds=10)
        args.update(kwargs)
        return inspect_runtime(self.root, raw, **args)

    def test_exact_bundle_never_grants_authority(self):
        result = self.inspect()
        self.assertEqual(result.file_count, 4)
        self.assertEqual(result.total_bytes, sum(map(len, self.files.values())))
        self.assertEqual(result.model_manifest_sha256, 'b'*64)
        self.assertFalse(result.execution_authority)
        self.assertFalse(result.external_authority)
        self.assertFalse(result.runtime_validated)

    def test_unlisted_file_or_directory_rejected(self):
        for name in ('unknown.dll', 'plugins'):
            with self.subTest(name=name):
                path = self.root / name
                if name == 'plugins':
                    path.mkdir()
                else:
                    path.write_bytes(b'x')
                with self.assertRaises(ValueError):
                    self.inspect()
                if path.is_dir():
                    path.rmdir()
                else:
                    path.unlink()

    def test_manifest_and_model_pin_and_budget(self):
        for args in (dict(expected_sha256='c'*64), dict(model_manifest_sha256='c'*64),
                     dict(byte_budget=100), dict(byte_budget=True), dict(timeout_seconds=0)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.inspect(**args)

    def test_duplicate_and_unknown_fields(self):
        for raw in (b'{"schema":1,"schema":1}', b'x'*32769):
            with self.assertRaises(ValueError):
                self.inspect(raw)
        self.manifest['command'] = 'ignored?'
        with self.assertRaises(ValueError):
            self.inspect()

    def test_unsafe_names_and_case_collision(self):
        item = self.manifest['files'][1]
        for name in ('../bad.dll', 'x.dll:stream', 'CON.dll', 'LLAMA-CLI.EXE', 'GGML.dll', 'evil.ps1'):
            with self.subTest(name=name):
                item['name'] = name
                with self.assertRaises(ValueError):
                    self.inspect()

    def test_required_files(self):
        for name in ('llama-cli.exe', 'LICENSE.txt', 'build-lock.json'):
            with self.subTest(name=name):
                rows = self.manifest['files']
                self.manifest['files'] = [row for row in rows if row['name'] != name]
                with self.assertRaises(ValueError):
                    self.inspect()
                self.manifest['files'] = rows

    def test_same_size_mutation_rejected(self):
        (self.root / 'ggml.dll').write_bytes(self.files['ggml.dll'][:-1] + b'x')
        with self.assertRaises(ValueError):
            self.inspect()

    def test_hardlink_rejected(self):
        with tempfile.TemporaryDirectory() as other:
            try:
                os.link(self.root / 'ggml.dll', Path(other) / 'alias.dll')
            except OSError:
                self.skipTest('hardlinks unavailable')
            with self.assertRaises(ValueError):
                self.inspect()

    def test_bad_native_magic_even_when_hash_matches(self):
        bad = b'XX' + self.files['llama-cli.exe'][2:]
        (self.root / 'llama-cli.exe').write_bytes(bad)
        self.manifest['files'][0]['sha256'] = digest(bad)
        with self.assertRaises(ValueError):
            self.inspect()

    def test_matching_hash_cannot_admit_wrong_native_architecture(self):
        for name, offset, value in (('llama-cli.exe', 132, 0xaa64),
                                    ('ggml.dll', 150, 0x22)):
            with self.subTest(name=name):
                bad = changed(self.files[name], offset, '<H', value)
                path = self.root / name
                row = next(row for row in self.manifest['files'] if row['name'] == name)
                path.write_bytes(bad)
                row['sha256'] = digest(bad)
                with self.assertRaises(ValueError):
                    self.inspect()
                path.write_bytes(self.files[name])
                row['sha256'] = digest(self.files[name])

    def test_matching_hash_cannot_admit_inconsistent_build_lock(self):
        lock = json.loads(self.files['build-lock.json'])
        lock['outputs'][0]['sha256'] = 'f'*64
        raw = encode(lock)
        (self.root / 'build-lock.json').write_bytes(raw)
        self.manifest['files'][-1].update(size=len(raw), sha256=digest(raw))
        with self.assertRaisesRegex(ValueError, 'BUILD_LOCK_OUTPUT_MISMATCH'):
            self.inspect()

    def test_build_lock_cap_before_filesystem(self):
        self.manifest['files'][-1]['size'] = 32769
        with patch('nexus_exchange.runtime_bundle.os.scandir') as scan:
            with self.assertRaisesRegex(ValueError, 'BUILD_LOCK_SIZE'):
                self.inspect(byte_budget=65536)
            scan.assert_not_called()

    def test_consent_and_halt_precede_filesystem(self):
        with patch('nexus_exchange.runtime_bundle.os.scandir') as scan:
            for args in (dict(approved=False), dict(halt_check=lambda: True), dict(approved=1)):
                with self.assertRaises(PermissionError):
                    self.inspect(**args)
            scan.assert_not_called()

    def test_reverse_pass_catches_earlier_rewrite(self):
        from nexus_exchange import runtime_bundle
        real = runtime_bundle._read
        changed = False
        def read(root, row, check, **kwargs):
            nonlocal changed
            result = real(root, row, check, **kwargs)
            if row['name'] == 'ggml.dll' and not changed:
                changed = True
                (root / 'llama-cli.exe').write_bytes(self.files['llama-cli.exe'][:-1] + b'z')
            return result
        with patch.object(runtime_bundle, '_read', side_effect=read):
            with self.assertRaises(ValueError):
                self.inspect()
        self.assertTrue(changed)


if __name__ == '__main__':
    unittest.main()
