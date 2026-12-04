import hashlib
import json
import unittest

from nexus_exchange.runtime_build_lock import check_build_lock

REV = 'a' * 40
PIN = 'b' * 64
FILES = [dict(name='llama-cli.exe', size=1024, sha256='c'*64),
         dict(name='ggml.dll', size=1024, sha256='d'*64),
         dict(name='LICENSE.txt', size=8, sha256='e'*64)]


def fixture_lock(revision=REV, files=FILES):
    return dict(schema=1, source='https://github.com/ggml-org/llama.cpp',
                revision=revision, platform='windows-x64', profile='cpu',
                recipe_sha256=PIN,
                tools=[dict(name='cmake', version='3.31.6', sha256=PIN),
                       dict(name='msvc', version='19.43.34808', sha256=PIN)],
                dependencies=[], outputs=[row.copy() for row in files])


def encode(lock):
    return json.dumps(lock, sort_keys=True).encode('utf-8')


class RuntimeBuildLockTests(unittest.TestCase):
    def check(self, lock=None, *, revision=REV, files=FILES):
        raw = encode(fixture_lock() if lock is None else lock) if not isinstance(lock, bytes) else lock
        return check_build_lock(raw, revision=revision, files=files)

    def test_complete_declared_lock(self):
        lock = fixture_lock()
        lock['dependencies'] = [dict(name='ggml-source', version='0.9.1', sha256=PIN)]
        self.assertIsNone(self.check(lock))

    def test_binds_exact_artifact_set_bytes_and_revision(self):
        for field, value in (('size', 1025), ('sha256', 'f'*64), ('name', 'other.dll')):
            lock = fixture_lock()
            lock['outputs'][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.check(lock)
        for outputs in (FILES[:-1], FILES + [FILES[0]], []):
            lock = fixture_lock()
            lock['outputs'] = outputs
            with self.assertRaises(ValueError):
                self.check(lock)
        with self.assertRaises(ValueError):
            self.check(revision='f'*40)

    def test_strict_provenance_and_profile(self):
        for key, value in (('schema', True), ('source', 'https://example.invalid/llama.cpp'),
                           ('profile', 'cuda'), ('platform', 'linux-x64'),
                           ('recipe_sha256', 'latest'), ('revision', 'main')):
            lock = fixture_lock()
            lock[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.check(lock)

    def test_toolchain_required_and_no_ambiguous_components(self):
        for tools in ([], [fixture_lock()['tools'][0]], fixture_lock()['tools']*2,
                      [dict(name='cmake', version='latest', sha256=PIN), fixture_lock()['tools'][1]],
                      [dict(name='cmake', version='3.31', sha256='bad'), fixture_lock()['tools'][1]]):
            lock = fixture_lock()
            lock['tools'] = tools
            with self.assertRaises(ValueError):
                self.check(lock)
        lock = fixture_lock()
        lock['dependencies'] = [dict(name='cmake', version='3.31', sha256=PIN)]
        with self.assertRaises(ValueError):
            self.check(lock)

    def test_unknown_fields_duplicate_json_and_bounds(self):
        for raw in (b'{}', b'{"schema":1,"schema":1}', b'\xff', b'x'*32769, b'['*3000):
            with self.assertRaises(ValueError):
                self.check(raw)
        lock = fixture_lock()
        lock['command'] = 'not admitted'
        with self.assertRaises(ValueError):
            self.check(lock)
        lock = fixture_lock()
        lock['dependencies'] = [dict(name=f'dep-{i}', version='1', sha256=PIN) for i in range(65)]
        with self.assertRaises(ValueError):
            self.check(lock)

    def test_output_order_irrelevant_but_types_strict(self):
        lock = fixture_lock()
        lock['outputs'].reverse()
        self.assertIsNone(self.check(lock))
        lock['outputs'][0]['size'] = True
        with self.assertRaises(ValueError):
            self.check(lock)


if __name__ == '__main__':
    unittest.main()
