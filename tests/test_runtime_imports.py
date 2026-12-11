import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from nexus_exchange import runtime_bundle
from test_pe_imports import import_fixture, modify


def encode(obj):
    return json.dumps(obj, sort_keys=True).encode()


def pin(raw):
    return hashlib.sha256(raw).hexdigest()


class RuntimeImportsTests(unittest.TestCase):
    def inspect(self, exe):
        files = {'llama-cli.exe': exe, 'ggml.dll': modify(import_fixture(), 150, '<H', 0x2022),
                 'LICENSE.txt': b'fixture license'}
        outputs = [dict(name=name, size=len(data), sha256=pin(data)) for name, data in files.items()]
        lock = dict(schema=1, source='https://github.com/ggml-org/llama.cpp', revision='a'*40,
                    platform='windows-x64', profile='cpu', recipe_sha256='b'*64,
                    tools=[dict(name=n, version='1.0', sha256='c'*64) for n in ('cmake','msvc')],
                    dependencies=[], outputs=outputs)
        files['build-lock.json'] = encode(lock)
        manifest = encode(dict(schema=1, backend='llama_cpp', platform='windows-x64',
                               revision='a'*40, model_manifest_sha256='d'*64,
                               files=[dict(name=n,size=len(d),sha256=pin(d)) for n,d in files.items()]))
        with tempfile.TemporaryDirectory() as directory:
            for name, data in files.items():
                (Path(directory)/name).write_bytes(data)
            return runtime_bundle.inspect_runtime(Path(directory), manifest, expected_sha256=pin(manifest),
                      model_manifest_sha256='d'*64, approved=True, halt_check=lambda: False,
                      byte_budget=65536, timeout_seconds=10)

    def test_receipt_reports_per_file_static_names_without_authority(self):
        result = self.inspect(import_fixture((b'KERNEL32.dll', b'GGML.dll')))
        self.assertEqual(result.static_imports, (('ggml.dll', ()),
                         ('llama-cli.exe', ('ggml.dll', 'kernel32.dll'))))
        self.assertEqual(result.unbundled_imports, ('kernel32.dll',))
        self.assertFalse(result.execution_authority)
        self.assertFalse(result.runtime_validated)

    def test_repinning_delay_import_does_not_admit_unsupported_layout(self):
        with self.assertRaisesRegex(ValueError, 'RUNTIME_PE_UNSUPPORTED_IMPORTS'):
            self.inspect(import_fixture(delay=True))

    def test_reverse_pass_must_agree_on_import_observation(self):
        real = runtime_bundle._read
        visits = 0
        def observed(root, row, check, **kwargs):
            nonlocal visits
            result = real(root, row, check, **kwargs)
            if row['name'] == 'llama-cli.exe':
                visits += 1
                if visits == 2:
                    return (result[0], ('other.dll',))
            return result
        with patch.object(runtime_bundle, '_read', side_effect=observed):
            with self.assertRaisesRegex(ValueError, 'RUNTIME_FILE_CHANGED'):
                self.inspect(import_fixture((b'ggml.dll',)))
        self.assertEqual(visits, 2)


if __name__ == '__main__':
    unittest.main()
